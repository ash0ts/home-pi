"""Submit a single approved BTIH to TorrServer in the media VPN namespace."""
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import re


_HASH = re.compile(r'[0-9a-f]{40}')
_MAX_RESPONSE = 4 * 1024 * 1024


class QueueError(Exception):
    """Safe to display without disclosing a magnet or the owner's queue."""


def _post(payload: dict):
    # Connect directly. Proxy environment variables and redirects must never
    # route the queue or a selected hash outside the shared network namespace.
    try:
        with closing(HTTPConnection('127.0.0.1', 8090, timeout=4)) as conn:
            conn.request('POST', '/torrents', body=json.dumps(payload).encode(),
                         headers={'Content-Type': 'application/json'})
            with conn.getresponse() as response:
                if response.status != 200:
                    raise QueueError('The media queue rejected the request.')
                data = response.read(_MAX_RESPONSE + 1)
                if len(data) > _MAX_RESPONSE:
                    raise QueueError('The media queue response was too large.')
                return json.loads(data.decode('utf-8'))
    except (HTTPException, OSError, ValueError, RecursionError):
        raise QueueError('Could not confirm the request with the media queue.') from None


def listed(infohash: str) -> bool:
    # MatriX.152 lists both active and saved items, including manual additions.
    # Its single-item "get" action can start peer traffic for an idle entry.
    items = _post({'action': 'list'})
    if not isinstance(items, list) or any(
        not isinstance(item, dict) or not isinstance(item.get('hash'), str)
        or not _HASH.fullmatch(item['hash']) for item in items
    ):
        raise QueueError('Could not read the media queue.')
    return any(item['hash'] == infohash for item in items)


def add(infohash: str, category: str = 'tv') -> None:
    """Confirm queue acceptance. TorrServer saves only after metadata arrives."""
    if not isinstance(infohash, str) or not _HASH.fullmatch(infohash):
        raise QueueError('Invalid release identifier.')
    if category not in ('tv', 'movie'):
        raise QueueError('Invalid queue category.')
    # The bridge serializes queue work before spawning this single-use worker.
    if listed(infohash):
        return
    result = _post({'action': 'add', 'link': 'magnet:?xt=urn:btih:' + infohash,
                    'category': category, 'save_to_db': True})
    if not isinstance(result, dict) or result.get('hash') != infohash:
        raise QueueError('The media queue did not confirm this release.')
