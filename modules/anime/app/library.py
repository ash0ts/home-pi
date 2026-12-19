"""Single-owner watchlist, volatile metadata cache and explicit queue approval."""
from bisect import bisect_right
from collections import defaultdict
import copy
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import threading
import time
from time import monotonic

from matching import matches, normalize_title
import bridge_client as bridge
from bridge_client import vpn_ready
import shelf
import suggestions


class Problem(Exception):
    """Only fixed, owner-facing messages belong here."""


def _read(path):
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return {'version': 1, 'following': {}, 'history': [], 'token': ''}
    if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600:
        raise ValueError('Expected private owner file')
    data = json.loads(path.read_text(encoding='utf-8'))
    if (data['version'] != 1 or not isinstance(data['following'], dict)
            or not isinstance(data['history'], list) or not isinstance(data['token'], str)):
        raise ValueError('Unsupported owner data')
    if not isinstance(data.get('holds', {}), dict) or not isinstance(data.get('pending', {}), dict):
        raise ValueError('Invalid owner decisions')
    if (not isinstance(data.get('shelf', {}), dict) or not isinstance(data.get('imports', []), list)
            or type(data.get('charts', False)) is not bool or type(data.get('auto_releases', False)) is not bool):
        raise ValueError('Invalid watchlist')
    return data


def _commit(path, data):
    # Do not truncate the previous library on a full disk or interrupted stop.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        try:
            out.write(json.dumps(data, allow_nan=False).encode())
            out.flush()
            os.fsync(out.fileno())
            os.replace(out.name, path)
            # Make the new directory entry durable before contacting the queue.
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(out.name).unlink(missing_ok=True)


def with_estimates(catalog, estimates):
    """A shared alias or conflicting time cannot establish a sub estimate."""
    index = defaultdict(set)
    for show in catalog:
        for name in [show['title'], *show['aliases']]:
            if key := normalize_title(name):
                index[key].add(show['id'])
    slots = defaultdict(set)
    for estimate in estimates:
        ids = set()
        for name in [estimate['title'], *estimate['aliases']]:
            ids.update(index.get(normalize_title(name), ()))
        if len(ids) == 1:
            slots[ids.pop(), estimate['episode']].add((estimate['sub_at'], estimate['delayed']))
    for show in catalog:
        times = slots[show['id'], show['episode']]
        row = dict(show)
        if len(times) == 1:
            row['sub_at'], row['delayed'] = next(iter(times))
        elif times:
            row['delayed'] = any(delayed for _, delayed in times)
            row['unresolved'] = True
        yield row


def _recent(row, now):
    # Allow small provider clock skew here. Approval still waits for publication.
    return now - suggestions.WINDOW <= row['published'] <= now + 300


def recent_releases(previous, batch, now):
    # Keep all variants of a hash together across polls. Never make an
    # ambiguous release look unambiguous by evicting only half a conflict.
    groups = defaultdict(dict)
    for sample, fresh in ((previous, False), (batch, True)):
        # A later poll can update swarm counts but cannot republish an old
        # release. Within one response use the lowest reported seeder count.
        seen = set()
        for row in sample:
            if not _recent(row, now):
                continue
            key = (row['hash'], row['title'], row.get('size'), row.get('imdb'),
                   row.get('name'), row.get('year'), row.get('season'), row.get('episode'), row.get('quality'))
            if fresh:
                row = dict(row, last_seen=now)
            group = groups[row['hash']]
            if key in group:
                other = group[key]
                row = dict(row, published=min(row['published'], other['published']))
                if key in seen:
                    counts = (other['seeders'], row['seeders'])
                    row['seeders'] = min((n for n in counts if n is not None), default=None)
            seen.add(key)
            group[key] = row
    result = []
    for group in sorted(groups.values(), key=lambda g: -max(r['published'] for r in g.values())):
        if len(result) + len(group) > 2500:
            break
        result.extend(group.values())
    return result


def _word(data, key, limit):
    value = data.get(key, '')
    if not isinstance(value, str) or len(value) > limit or not all(c.isprintable() for c in value):
        raise Problem('Check your entry and try again.')
    return value.strip()


def _number(data, key, low, high):
    value = data.get(key)
    if type(value) is not int or not low <= value <= high:
        raise Problem('Enter a whole number in the allowed range.')
    return value


class Library:
    # A single worker owns polling. No network request to a provider holds
    # the owner lock. A slow catalog should not prevent editing a follow.
    intervals = {'catalog': 3600, 'subs': 1800, 'releases': 600, 'movie': 21600, 'series': 21600,
                 **suggestions.INTERVALS}

    def __init__(self, path):
        self.path = path
        self.data = _read(path)
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.cache = {source: [] for source in self.intervals}
        self.feeds = {source: {} for source in self.intervals}
        self.shows = []
        self.candidates = []
        self.connected = False
        self.last_poll = None
        self.sending = False
        self.transitions = []
        self._index_shelf()
        self._changed()

    def _changed(self):
        # A new process must also invalidate the phone's cached session.
        self.revision = secrets.token_hex(8)

    def _save(self, data):
        _commit(self.path, data)
        self.data = data
        self._changed()

    def _active(self, name):
        if name in suggestions.KINDS:
            return self.data.get('auto_releases', False) and any(
                item['kind'] == suggestions.KINDS[name] for item in self.data.get('shelf', {}).values())
        if name in shelf.KINDS:
            return self.data.get('charts', False)
        return (name == 'catalog' or name == 'subs' and bool(self.data['token'])
                or name == 'releases' and bool(self.data['following']))

    def _index_shelf(self):
        watchlist = self.data.get('shelf', {})
        self.suggested = list(suggestions.index(watchlist, self.cache))
        self.dates = suggestions.release_dates(watchlist, self.cache)
        self.suggestion_times = sorted(suggestions.transitions(self.suggested, self.dates))

    def _sync_shelf(self):
        # Replacing the state invalidates a response still in flight, even if
        # the last title was removed and immediately saved again.
        for source in (*shelf.KINDS, *suggestions.KINDS):
            if not self._active(source):
                self.cache[source] = []
                self.feeds[source] = {}
        self._index_shelf()
        self.wake.set()

    def _remember_holds(self, shows, now, fresh_subs):
        # Episode IDs survive title changes. Keep a delay or disagreement
        # through raw-only, absent or ambiguous rows and through restarts.
        # Retire old keys once the episode has left the rolling schedule.
        old = self.data.get('holds', {})
        holds = dict(old)
        for show in shows:
            key = f"{show['id']}:{show['episode']}"
            if key in holds and show['air_at'] != holds[key]['air_at']:
                holds[key] = dict(holds[key], air_at=show['air_at'])
            if not fresh_subs and key in holds:
                continue
            if show.get('delayed') or show.get('unresolved') or show.get('sub_at', 0) > now:
                holds[key] = {k: show[k] for k in ('air_at', 'sub_at', 'delayed', 'unresolved') if k in show}
            elif 'sub_at' in show:
                holds.pop(key, None)
        holds = {key: row for key, row in holds.items() if row['air_at'] >= now - 14 * 86400}
        if old != holds:
            self._save(dict(self.data, holds=holds))

    def _index(self, refreshed=None):
        shows = list(with_estimates(self.cache['catalog'], self.cache['subs']))
        if refreshed in ('subs', 'catalog') and self._active('subs'):
            self._remember_holds(shows, int(time.time()), refreshed == 'subs')
        for show in shows:
            key = f"{show['id']}:{show['episode']}"
            hold = self.data.get('holds', {}).get(key)
            if hold:
                for k in ('sub_at', 'delayed', 'unresolved'):
                    show.pop(k, None)
                    if k in hold:
                        show[k] = hold[k]
        self.shows = shows
        self.candidates = matches(self.shows, self.cache['releases'], self.data['following'])
        # Crossing an air time or availability limit changes the view even
        # between successful polls. Keep the status read independent of its size.
        times = [s[k] for s in self.shows for k in ('air_at', 'sub_at') if k in s]
        for row in self.candidates:
            times.extend((row['published'], row['published'] + suggestions.WINDOW + 1,
                          row['last_seen'] + 2 * self.intervals['releases'] + 1))
        self.transitions = sorted(times)
        self._changed()

    def _token_active(self, state):
        with self.lock:
            # Disconnecting replaces the state even if the same token returns.
            return self.feeds['subs'] is state and self._active('subs')

    def poll(self):
        """A completed pass measures worker progress even during a VPN outage."""
        self._refresh()
        with self.lock:
            self.last_poll = int(time.time())

    def _refresh(self):
        started = monotonic()
        connected = vpn_ready()
        with self.lock:
            self.connected = connected
        if not connected:
            return
        for name, interval in self.intervals.items():
            now = int(time.time())
            with self.lock:
                state = self.feeds[name]
                if not self._active(name) or now < state.get('next', 0):
                    continue
                # Finish a long first pass below the 210s startup grace and
                # immediately resume due work. Each extra read has a 14s cap.
                if name in suggestions.KINDS and monotonic() - started >= 180:
                    self.wake.set()
                    return
                state['busy'] = True
                self._changed()
                token = self.data['token']
            try:
                # The bridge checks VPN readiness again for every request.
                if name == 'catalog':
                    batch = bridge.catalog(now)
                elif name == 'subs':
                    batch = bridge.subs(token, now, active=lambda: self._token_active(state))
                elif name in shelf.KINDS:
                    batch = shelf.chart(bridge.screen(name))
                    if not batch:
                        raise bridge.SourceError()
                else:
                    batch = bridge.releases() if name == 'releases' else bridge.latest(name)
                    if not any(_recent(row, now) for row in batch):
                        raise bridge.SourceError()
                with self.lock:
                    if state is not self.feeds[name] or not self._active(name):
                        continue  # The owner disconnected or changed this source.
                    previous = self.cache[name]
                    if name == 'releases' or name in suggestions.KINDS:
                        batch = recent_releases(previous, batch, now)
                    self.cache[name] = batch
                    try:
                        if name in shelf.KINDS or name in suggestions.KINDS:
                            self._index_shelf()
                        else:
                            self._index(name)
                    except OSError:
                        self.cache[name] = previous
                        raise
                    state.update(checked=now, failed=False, next=now + interval)
            except (bridge.SourceError, OSError):
                with self.lock:
                    state.update(failed=True, next=now + suggestions.INTERVALS.get(name, 600))
            finally:
                with self.lock:
                    state.pop('busy', None)
                    self._changed()

    def work(self):
        while True:
            self.wake.clear()
            self.poll()
            self.wake.wait(30)

    def _healthy(self, now):
        return self.last_poll is not None and 0 <= now - self.last_poll <= 240

    def _queue_pause(self, now):
        if not self.connected:
            return 'Waiting for the media VPN.'
        if not self._healthy(now):
            return 'Waiting for the source worker to finish a check.'
        return ''

    def _pause(self, now):
        if reason := self._queue_pause(now):
            return reason
        for name, interval in self.intervals.items():
            if name in shelf.KINDS or name in suggestions.KINDS:
                continue  # Independent movie and TV checks never gate anime.
            state = self.feeds[name]
            if self._active(name) and (state.get('busy') or state.get('failed') or not state.get('checked')
                                      or not 0 <= now - state['checked'] <= 2 * interval):
                return 'Waiting for fresh source data.'
        return ''

    def _review(self, now):
        return suggestions.Review(self.data, self.cache, self.suggested, self.dates, now)

    def _options(self, review):
        now = review.now
        slots = {(s['id'], s['episode']): s for s in self.shows}
        pause = 'Check the pending send in History.' if self.data.get('pending') else self._pause(now)
        for row in self.candidates:
            if not review.automatic(row, anime=True):
                continue
            show = slots[row['id'], row['episode']]
            stale = not 0 <= now - row['last_seen'] <= 2 * self.intervals['releases']
            reason = 'Waiting for this release to reappear' if stale else row['reason'] or pause
            if not reason:
                if now < show['air_at']:
                    reason = 'Waiting for broadcast'
                elif row['published'] < show['air_at'] - 6 * 3600:
                    reason = 'Posted too far ahead of broadcast'
                elif now < show.get('sub_at', 0):
                    reason = 'Waiting for the estimated sub time'
                elif not 0 <= now - row['published'] <= suggestions.WINDOW:
                    reason = 'Outside the release window'
            yield dict(row, eligible=not reason, reason=reason, seeders=None if stale else row['seeders'])

    def _suggestions(self, review):
        pause = 'Check the pending send in History.' if self.data.get('pending') else self._queue_pause(review.now)
        return suggestions.options(review, self.suggested, self.feeds, pause)

    def _status(self, now):
        healthy = self._healthy(now)
        transition = bisect_right(self.transitions, now) + bisect_right(self.suggestion_times, now)
        paused = bool(self._pause(now))
        revision = f'{self.revision}.{transition}.{int(self.connected)}.{int(healthy)}.{int(paused)}'
        return {'revision': revision, 'now': now, 'healthy': healthy, 'last_poll': self.last_poll}

    def status(self):
        with self.lock:
            sources = {name: {'active': self._active(name), 'checked': feed.get('checked'),
                              'failed': feed.get('failed', False)} for name, feed in self.feeds.items()
                       if name not in suggestions.KINDS or self._active(name)}
            return dict(self._status(int(time.time())), sources=sources)

    def summary(self, identity):
        with self.lock:
            if identity.startswith('tt'):
                return next(({'description': row['description']} for kind in shelf.KINDS
                             for row in self.cache[kind] if row['id'] == identity), None)
            return next(({'description': s.get('description', '')}
                         for s in self.shows if s['id'] == identity), None)

    def snapshot(self):
        with self.lock:
            now = int(time.time())
            shows = [{k: v for k, v in s.items() if k != 'description'} for s in self.shows]
            review = self._review(now)
            options = sorted(self._options(review), key=lambda row: not row['eligible'])
            pending = self.data.get('pending')
            return {**self._status(now), 'connected': self.connected, 'pause': self._pause(now),
                    'charts': {kind: [shelf.preview(item) for item in self.cache[kind]] for kind in shelf.KINDS},
                    'shelf': self.data.get('shelf', {}), 'imports': list(shelf.options(self.data, review)),
                    'auto_releases': self.data.get('auto_releases', False), 'suggestions': self._suggestions(review),
                    'queue_pause': self._queue_pause(now),
                    'sources': {k: dict(v, active=self._active(k)) for k, v in self.feeds.items()},
                    'shows': shows, 'following': self.data['following'], 'history': self.data['history'],
                    'pending': dict(pending, busy=self.sending) if pending else None, 'matches': options[:500]}

    def change(self, request):
        action = request.get('action')
        if action in ('queue', 'queue_screen', 'queue_auto', 'check', 'dismiss'):
            self._queue(action, request)
            return
        with self.lock:
            data = copy.deepcopy(self.data)
            if action in shelf.EDITS:
                try:
                    shelf.edit(data, request, self.cache)
                except ValueError as error:
                    raise Problem(str(error)) from None
                self._save(data)
                if action in ('save_title', 'remove_title'):
                    self._sync_shelf()
                return
            if action in ('charts', 'auto_releases') and type(request.get('enabled')) is bool:
                data[action] = request['enabled']
                self._save(data)
                self._sync_shelf()
                return
            identity = _word(request, 'id', 12)
            following = data['following']
            if action == 'follow':
                show = next((s for s in self.shows if s['id'] == identity), None)
                if not show or (len(following) >= 100 and identity not in following):
                    raise Problem('Choose a current series. You can follow up to 100.')
                following.setdefault(identity, {'title': show['title'], 'alias': '', 'offset': 0, 'group': ''})
            elif action == 'unfollow' and identity in following:
                del following[identity]
            elif action == 'preferences' and identity in following:
                following[identity].update(alias=_word(request, 'alias', 240), group=_word(request, 'group', 64),
                                           offset=_number(request, 'offset', -9999, 9999))
            elif action == 'connect':
                token = _word(request, 'token', 4096)
                if data['token'] or not re.fullmatch(r'[!-~]+', token):
                    raise Problem('Check the app token or disconnect the existing one first.')
                data['token'] = token
            elif action == 'disconnect':
                data['token'] = ''
                data.pop('holds', None)
            elif action in ('progress', 'forget'):
                digest = _word(request, 'hash', 40)
                item = next((r for r in data['history'] if r['hash'] == digest), None)
                if not item:
                    raise Problem('This release is no longer in your history.')
                if action == 'forget':
                    data['history'].remove(item)
                else:
                    if type(request.get('watched')) is not bool:
                        raise Problem('Choose a watch status.')
                    item.update(minutes=_number(request, 'minutes', 0, 999), watched=request['watched'])
                # Review reads history on demand. Editing progress or releasing
                # a slot changes neither provider inputs nor the title index.
                self._save(data)
                return
            else:
                raise Problem('Refresh the page and try again.')
            self._save(data)
            for name in ('subs', 'releases'):
                if not self._active(name):
                    self.feeds[name] = {}
                    self.cache[name] = []
            self._index()
            self.wake.set()

    def _approve(self, request, digest):
        now = int(time.time())
        review = self._review(now)
        if request['action'] in ('queue_screen', 'queue_auto'):
            if reason := self._queue_pause(now):
                raise Problem(reason)
            try:
                choices = (self._suggestions(review) if request['action'] == 'queue_auto'
                           else shelf.options(self.data, review))
                entry = shelf.approve(self.data, request, choices)
            except ValueError as error:
                raise Problem(str(error)) from None
            pending = dict(entry, sent=now, decision=secrets.token_hex(12))
            self._save(dict(self.data, pending=pending))
            return
        identity = _word(request, 'id', 12)
        episode = _number(request, 'episode', 1, 99999)
        row = next((r for r in self._options(review) if r['eligible'] and r['id'] == identity
                    and r['episode'] == episode and r['hash'] == digest), None)
        if not row:
            raise Problem('This match is unavailable or already sent. Refresh and check the episode.')
        pending = dict(id=identity, title=self.data['following'][identity]['title'], episode=episode,
                       hash=digest, release=row['title'], sent=now, decision=secrets.token_hex(12))
        self._save(dict(self.data, pending=pending))

    def _queue(self, action, request):
        digest = _word(request, 'hash', 40)
        submit = action in ('queue', 'queue_screen', 'queue_auto')
        # Neither the VPN check nor the queue request holds the library lock.
        # Revalidate the selection after the VPN check, then persist the intent.
        if not vpn_ready():
            with self.lock:
                self.connected = False
            raise Problem('The media VPN is unavailable. Wait before sending.')
        with self.lock:
            pending = self.data.get('pending')
            if self.sending:
                raise Problem('A queue request is already in progress.')
            if submit:
                if pending:
                    raise Problem('Check the pending send in History first.')
                self._approve(request, digest)
                movie = self.data['pending'].get('kind') == 'movie'
            elif (not pending or pending['hash'] != digest or pending['decision'] != request.get('decision')
                  or (action == 'dismiss' and not pending.get('missing'))):
                raise Problem('Refresh History and check the pending send.')
            self.sending = True
            self._changed()
        try:
            if submit:
                if movie:
                    bridge.add(digest, category='movie')
                else:
                    bridge.add(digest)
                accepted = True
            else:
                # A list read cannot start a torrent. Never replay an add on
                # restart, an uncertain response or a missing queue entry.
                accepted = bridge.listed(digest)
            with self.lock:
                # Merge with any edits the owner made while the request ran.
                data = dict(self.data)
                entry = dict(data.pop('pending'))
                if accepted:
                    shelf.complete(data, entry)
                    entry.pop('decision')
                    entry.pop('missing', None)
                    data['history'] = [dict(entry, minutes=0, watched=False), *data['history'][:499]]
                elif action == 'check':
                    data['pending'] = dict(entry, missing=True)
                self._save(data)
        except bridge.QueueError:
            raise Problem('Queue unconfirmed. Open History to check the pending send.') from None
        finally:
            with self.lock:
                self.sending = False
                self._changed()
