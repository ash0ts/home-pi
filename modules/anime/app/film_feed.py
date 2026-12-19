"""Read one public YTS release page without disclosing the owner's watchlist."""
import re
import unicodedata
from urllib.request import Request

import sources


_URL = 'https://movies-api.accel.li/api/v2/list_movies.json?limit=50&sort_by=date_added&order_by=desc'
_TYPES = {'bluray': 'BluRay', 'web': 'WEB', 'webrip': 'WEBRip'}
_CODECS = {'x264': 'x264', 'x265': 'x265', 'av1': 'AV1'}


def _film_name(value):
    name = sources._text(value, 160)
    normalized = unicodedata.normalize('NFKC', name)
    if (not name.isprintable() or not re.search(r'[^\W_]', normalized)
            or re.search(r'[<>\\]|//|(?:https?|magnet|ftp|file|data|javascript|urn):|www\.|%[0-9a-f]{2}',
                         normalized, re.I)):
        return ''
    return name


def latest() -> list[dict]:
    """Retain distinct claims for the same hash so the matcher can reject conflicts."""
    result = sources._fetch(Request(_URL))
    if (not isinstance(result, dict) or result.get('status') != 'ok'
            or not isinstance(result.get('data'), dict)):
        raise sources.SourceError()
    rows = []
    for film in sources._objects(result['data'].get('movies'), 50):
        name = _film_name(film.get('title'))
        year = sources._number(film.get('year'), 2100, minimum=1870)
        imdb = film.get('imdb_code')
        if (not name or not year or not isinstance(imdb, str)
                or not re.fullmatch(r'tt[0-9]{7,10}', imdb) or film.get('adult') or film.get('isAdult')):
            continue
        for item in sources._objects(film.get('torrents'), 10):
            digest = item.get('hash')
            quality = sources._text(item.get('quality'), 8).lower()
            published = sources._number(item.get('date_uploaded_unix'))
            size = sources._number(item.get('size_bytes'), 2**53 - 1)
            if (not isinstance(digest, str) or not re.fullmatch(r'[0-9a-fA-F]{40}', digest)
                    or quality not in ('480p', '720p', '1080p', '2160p') or not published or not size):
                continue
            medium = _TYPES.get(sources._text(item.get('type'), 16).lower())
            codec = _CODECS.get(sources._text(item.get('video_codec'), 16).lower())
            title = ' '.join(filter(None, (name, f'({year})', quality, medium, codec)))
            rows.append(dict(title=title, name=name, year=year, imdb=imdb, quality=quality,
                             hash=digest.lower(), published=published, size=size,
                             seeders=sources._number(item.get('seeds'), minimum=0)))
    if not rows:
        raise sources.SourceError()
    return rows
