"""Private Read and Home lists. Links are bookmarks, never server-side requests."""
from datetime import date
import json
import os
import re
import secrets
import stat
import threading
import unicodedata
from urllib.parse import unquote, urlsplit

from library import Problem, _commit


KINDS = {'read': ('manga', 'manhwa', 'paper', 'talk', 'article'),
         'home': ('task', 'shopping', 'record', 'routine')}
FIELDS = {'id', 'title', 'kind', 'url', 'place', 'notes', 'due', 'done'}
LIMIT = 100
# Includes room for the persisted JSON's escaped non-BMP characters.
MAX_BYTES = 3 * 1024 * 1024
STALE = 'This list changed. Refresh and review the latest version before editing.'


def _unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError()
    return row


def _identifier(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{24}', value) is not None


def _link(value):
    """Accept ordinary publisher paths and only known public query parameters."""
    if not value.startswith('https://') or '#' in value or ' ' in value:
        return False
    parts = urlsplit(value)
    host = parts.netloc.lower()
    if (len(host) > 253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}', host)
            or host.endswith(('.localhost', '.local', '.lan', '.home', '.internal', '.arpa', '.ts.net'))):
        return False
    for segment in parts.path.split('/'):
        text = unquote(segment, errors='strict')
        if (text.lower() in ('.', '..', 'token', 'auth', 'password', 'access_token')
                or not all(c.isalnum() or c in "-._~()' ," for c in text)):
            return False
    if not parts.query:
        return True
    if host in ('webtoons.com', 'www.webtoons.com', 'm.webtoons.com'):
        return re.fullmatch(r'title_no=[0-9]{1,10}(?:&episode_no=[0-9]{1,10})?', parts.query) is not None
    if host in ('youtube.com', 'www.youtube.com', 'm.youtube.com') and parts.path == '/watch':
        return re.fullmatch(r'v=[a-zA-Z0-9_-]{11}', parts.query) is not None
    return False


def _text(row, key, limit):
    value = row.get(key, '')
    # Japanese full-width spaces and nonbreaking spaces in paper excerpts are
    # valid text. Reject controls, lone surrogates and directional overrides.
    if (not isinstance(value, str) or len(value) > limit
            or not all(c.isprintable() or (key == 'notes' and c == '\n')
                       or (key != 'url' and unicodedata.category(c) == 'Zs') for c in value)):
        raise ValueError()
    return value if key == 'notes' else value.strip()


def _item(section, row):
    if (not isinstance(row, dict) or row.keys() - FIELDS or row.get('kind') not in KINDS[section]
            or not _identifier(row.get('id')) or type(row.get('done', False)) is not bool):
        raise ValueError()
    title = _text(row, 'title', 140)
    url = _text(row, 'url', 512)
    place = _text(row, 'place', 80)
    notes = _text(row, 'notes', 1600)
    due = _text(row, 'due', 10)
    if not title or (section == 'read' and due) or (section == 'home' and (url or place)):
        raise ValueError()
    if due and date.fromisoformat(due).isoformat() != due:
        raise ValueError()
    if url and not _link(url):
        raise Problem('Use a direct HTTPS link without sign-in details, tracking parameters or fragments.')
    return dict(id=row['id'], kind=row['kind'], title=title, url=url, place=place,
                notes=notes, due=due, done=row.get('done', False))


def _edit(name, items, edit):
    if edit.get('action') == 'save' and edit.keys() == {'revision', 'action', 'item'}:
        row = edit['item']
        if not isinstance(row, dict):
            raise ValueError()
        if 'id' not in row:
            if len(items) >= LIMIT:
                raise Problem('This list holds 100 entries. Remove one before adding another.')
            return [_item(name, dict(row, id=secrets.token_hex(12))), *items]
        item = _item(name, row)
        key, first = item['id'], [item]
    elif (edit.get('action') == 'remove' and edit.keys() == {'revision', 'action', 'id'}
          and _identifier(edit['id'])):
        key, first = edit['id'], []
    else:
        raise ValueError()
    rest = [row for row in items if row['id'] != key]
    if len(rest) == len(items):
        raise Problem(STALE)
    return first + rest


class Section:
    """One private sidecar per list. Only the owner process can mount /data."""
    def __init__(self, directory, name):
        self.path = directory / (name + '.json')
        self.name = name
        self.lock = threading.Lock()

    def _read(self):
        def opener(path, flags):
            return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)

        try:
            with open(self.path, 'rb', opener=opener) as source:
                meta = os.fstat(source.fileno())
                if (not stat.S_ISREG(meta.st_mode) or stat.S_IMODE(meta.st_mode) != 0o600
                        or meta.st_uid != os.getuid() or meta.st_nlink != 1 or meta.st_size > MAX_BYTES):
                    raise OSError()
                raw = source.read(meta.st_size + 1)
        except FileNotFoundError:
            return {'revision': 'new-' + self.name, 'items': []}
        try:
            if len(raw) != meta.st_size:
                raise ValueError()
            data = json.loads(raw.decode(), object_pairs_hook=_unique)
            if (not isinstance(data, dict) or data.keys() != {'version', 'revision', 'items'}
                    or data['version'] != 1 or type(data['version']) is not int
                    or not _identifier(data['revision']) or not isinstance(data['items'], list)
                    or len(data['items']) > LIMIT or any(_item(self.name, r) != r for r in data['items'])
                    or len({r['id'] for r in data['items']}) != len(data['items'])):
                raise ValueError()
        except (ValueError, Problem, RecursionError):
            raise OSError() from None  # Never replace a malformed or newer file.
        return {'revision': data['revision'], 'items': data['items']}

    def request(self, body=None):
        """Read on demand. Compare and commit the edit under the same lock."""
        with self.lock:
            current = self._read()
            if body is None:
                return current
            edit = json.loads(body.decode(), object_pairs_hook=_unique)
            if not isinstance(edit, dict) or not isinstance(edit.get('revision'), str):
                raise ValueError()
            if edit['revision'] != current['revision']:
                raise Problem(STALE)
            items = _edit(self.name, current['items'], edit)
            result = dict(revision=secrets.token_hex(12), items=items)
            _commit(self.path, dict(version=1, **result))
            return result
