"""Owner-side API. Only the bridge has a network interface."""
import json
import time

import chapters as chapter_feed
import ipc


class SourceError(Exception):
    pass


class QueueError(Exception):
    pass


def _call(action, **fields):
    request = json.dumps(dict(fields, action=action), ensure_ascii=False).encode() + b'\n'
    if len(request) > ipc.REQUEST_LIMIT:
        raise SourceError()
    try:
        budget = ipc.BUDGET[action] + 2
        deadline = time.monotonic() + budget
        with ipc.connect(ipc.RPC, budget) as conn:
            conn.sendall(request)
            data = bytearray()
            while len(data) <= ipc.REPLY_LIMIT:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SourceError()
                conn.settimeout(remaining)
                block = conn.recv(65536)
                if not block:
                    return json.loads(data)
                data.extend(block)
            raise SourceError()
    except (OSError, ValueError, RecursionError):
        raise SourceError() from None


def vpn_ready():
    try:
        return _call('ready') is True
    except SourceError:
        return False


def _rows(action, **fields):
    rows = _call(action, **fields)
    if not isinstance(rows, list):
        raise SourceError()
    return rows


def catalog(now):
    return _rows('catalog', now=now)


def releases():
    return _rows('releases')


def latest(source):
    if source not in ('films', 'episodes'):
        raise SourceError()
    return _rows(source)


def chapters(url):
    if not url or chapter_feed.series(url) != url:
        raise SourceError()
    rows = _rows('chapters', url=url)
    if not chapter_feed.valid_reply(url, rows):
        raise SourceError()
    return rows


def screen(kind):
    if kind not in ('movie', 'series'):
        raise SourceError()
    return _rows('screen', kind=kind)


def subs(token, now, *, active):
    result = []
    for offset in (-1, 0, 1):
        if not active():
            raise SourceError()
        result.extend(_rows('week', token=token, now=now, offset=offset))
        if len(result) > 3000:
            raise SourceError()
    return result


def _queue(action, digest, category='tv'):
    try:
        # Keep TV, Anime and membership checks compatible with the original wire format.
        if category == 'tv':
            answer = _call(action, digest=digest)
        elif action == 'add' and category == 'movie':
            answer = _call(action, digest=digest, category='movie')
        else:
            raise QueueError('Invalid queue category.')
        if type(answer) is bool:
            return answer
    except SourceError:
        pass
    raise QueueError('Could not confirm this release with the queue.')


def listed(digest):
    return _queue('listed', digest)


def add(digest, category='tv'):
    if not _queue('add', digest, category):
        raise QueueError('Could not confirm this release with the queue.')
