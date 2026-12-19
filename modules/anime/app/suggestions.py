"""Match recent public release metadata locally. Only Library may authorize a send."""
from calendar import timegm
from collections import Counter, defaultdict

from screen_match import title_key
from shelf import reserved, slot_key

KINDS = {'films': 'movie', 'episodes': 'series'}
INTERVALS = {'films': 600, 'episodes': 1800}
WINDOW = 7 * 86400
MAX_DATE_HOLDS = 100


def _chart_dates(series):
    if 'schedule' in series:
        yield from series['schedule']
    else:
        # A previous bridge may still return hints during a rolling update.
        for row in series.get('episodes', []):
            yield row['season'], row['episode'], row['air_at']


def date_holds(saved, previous, chart, now):
    """Keep only blocking evidence for saved series. Missing rows resolve nothing."""
    holds = {key: rows for key, rows in previous.items() if key in saved}
    for series in chart:
        key = series['key']
        if key not in saved:
            continue
        old = holds.pop(key, [])
        # On overflow require a positive chart date for this title instead
        # of silently forgetting individual holds. Removing the title resets it.
        if old is None or series.get('date_overflow'):
            holds[key] = None
            continue
        dates = {(season, episode): stamp for season, episode, stamp in old}
        dates.update(((season, episode), stamp) for season, episode, stamp in _chart_dates(series))
        blocked = [[s, e, stamp] for (s, e), stamp in sorted(dates.items())
                   if stamp is None or stamp > now]
        if blocked:
            holds[key] = blocked if len(blocked) <= MAX_DATE_HOLDS else None
    return holds


def release_dates(watchlist, cache, holds):
    # A yearless episode still cannot precede the saved series premiere year.
    dates = {(key, 0, 0): timegm((item['year'], 1, 1, 0, 0, 0)) for key, item in watchlist.items()}
    for key, blocked in holds.items():
        for season, episode, stamp in blocked or ():
            dates[key, season, episode] = None if stamp is None else max(stamp, dates[key, 0, 0])
    for series in cache['series']:
        key = series['key']
        if key not in watchlist:
            continue
        for season, episode, air_at in _chart_dates(series):
            dates[key, season, episode] = None if air_at is None else max(air_at, dates[key, 0, 0])
    for key, blocked in holds.items():
        if blocked is None:
            dates[key, 0, 0] = None
    return dates


class Review:
    """One view of all local decisions and source claims, rebuilt under the owner lock."""
    def __init__(self, data, cache, candidates, dates, now):
        self.used, self.taken = reserved(data)
        self.imports = {r['hash'] for r in data.get('imports', [])}
        # Unmatched and ambiguous labels count as evidence too.
        self.anime = {r['hash'] for r in cache['releases']}
        self.screen = {r['hash'] for source in KINDS for r in cache[source]}
        self.identified = {r['hash']: r for r in candidates}
        self.dates = dates
        self.now = now

    def available(self, row):
        return row['hash'] not in self.used and slot_key(row) not in self.taken

    def automatic(self, row, *, anime):
        # A manual match owns the review card until the owner discards it.
        other = self.screen if anime else self.anime
        return self.available(row) and row['hash'] not in self.imports and row['hash'] not in other

    def conflicting_import(self, row):
        digest = row['hash']
        if digest in self.anime:
            return True
        if digest not in self.screen:
            return False
        match = self.identified.get(digest)
        if not match or slot_key(match) != slot_key(row):
            return True
        return bool(match['quality'] and row['quality'] and match['quality'] != row['quality'])

    def air_at(self, row):
        return self.dates.get(slot_key(row), self.dates[row['id'], 0, 0])

    def date_hold(self, row):
        air_at = self.air_at(row)
        if air_at is None:
            if slot_key(row) not in self.dates:
                return 'Episode list too large. Wait for a chart with this episode date.'
            return 'Conflicting episode dates. Wait for the next chart update.'
        if self.now < air_at:
            return 'Ahead of the listed date'
        return ''


def index(watchlist, cache):
    """An episode number never disambiguates two series with the same name."""
    names = defaultdict(list)
    for key, item in watchlist.items():
        names[item['kind'], title_key(item['title'])].append((key, item))
    charts = {row['key']: row for kind in KINDS.values() for row in cache[kind]}
    film_ids = defaultdict(set)
    for row in cache['films']:
        film_ids[title_key(row['name']), row['year']].add(row['imdb'])
    # The rolling cache keeps conflicting labels, even across polls. Do not
    # choose a convenient variant just because only one of them matches.
    counts = Counter(r['hash'] for source in KINDS for r in cache[source])
    for source, kind in KINDS.items():
        for row in cache[source]:
            if counts[row['hash']] != 1:
                continue
            choices = names.get((kind, title_key(row['name'])), ())
            if row['year'] is not None:
                choices = [(k, item) for k, item in choices if item['year'] == row['year']]
            if len(choices) != 1:
                continue
            key, item = choices[0]
            chart = charts.get(key, {})
            if kind == 'movie':
                expected = item.get('imdb') or chart.get('id')
                if expected and expected != row['imdb']:
                    continue
                if not expected and len(film_ids[title_key(row['name']), row['year']]) != 1:
                    continue
            yield dict(row, source=source, id=key, season=row.get('season', 0), episode=row.get('episode', 0))


def transitions(candidates, dates):
    yield from (date for date in dates.values() if date is not None)
    for row in candidates:
        yield row['published']
        yield row['published'] + WINDOW + 1
        yield row['last_seen'] + 2 * INTERVALS[row['source']] + 1


def _hold(row, feed, now):
    interval = INTERVALS[row['source']]
    if feed.get('busy') or feed.get('failed') or not 0 <= now - feed.get('checked', 0) <= 2 * interval:
        return 'Waiting for a successful release check'
    if not 0 <= now - row['last_seen'] <= 2 * interval:
        return 'Waiting for this release to reappear'
    if not 0 <= now - row['published'] <= WINDOW:
        return 'Outside the release window'
    if row['seeders'] == 0:
        return 'No seeders reported'
    return ''


def options(review, candidates, feeds, pause):
    """Exclude prior decisions across all categories. Prefer 1080p for direct play."""
    rows = []
    for row in candidates:
        if not review.automatic(row, anime=False):
            continue
        reason = pause or review.date_hold(row) or _hold(row, feeds[row['source']], review.now)
        rows.append(dict(row, air_at=review.air_at(row), reason=reason,
                         seeders=None if reason else row['seeders']))
    return sorted(rows, key=lambda r: (bool(r['reason']), r['quality'] != '1080p',
                                       -(r['seeders'] or 0), -r['published'], r['hash']))[:250]
