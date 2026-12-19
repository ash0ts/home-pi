"""Fetch bounded, public metadata. No searches, trackers or media requests."""
from datetime import datetime, timezone
import html
from http.client import HTTPException
import json
import re
import time
import unicodedata
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class SourceError(Exception):
    """A provider failed. Do not expose upstream messages or credentials."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_HTTP = build_opener(ProxyHandler({}), _NoRedirect())
_LIMIT = 2 * 1024 * 1024
_WEEK = 7 * 86400
_PAGES = 16
# Cinemeta's public v3 catalog redirects here. Retain the no-redirect policy
# and request just the two fixed popular lists, independent of owner choices.
_SCREEN_URLS = {
    'movie': 'https://cinemeta-catalogs.strem.io/top/catalog/movie/top.json',
    'series': 'https://cinemeta-catalogs.strem.io/top/catalog/series/top.json',
}


def _read(request, accept):
    request.add_header('Accept', accept)
    request.add_header('User-Agent', 'HomePi/1.0 (personal media library)')
    try:
        with _HTTP.open(request, timeout=8) as response:
            data = response.read(_LIMIT + 1)
            if response.status != 200 or len(data) > _LIMIT:
                raise SourceError()
            return data
    except HTTPError as error:
        error.close()
        raise SourceError() from None
    except (HTTPException, OSError, ValueError, RecursionError):
        raise SourceError() from None


def _fetch(request):
    try:
        return json.loads(_read(request, 'application/json').decode('utf-8'))
    except (ValueError, RecursionError):
        raise SourceError() from None


def _objects(value, limit):
    if (not isinstance(value, list) or len(value) > limit
            or any(not isinstance(obj, dict) for obj in value)):
        raise SourceError()
    return value


def _number(value, maximum=2**31 - 1, minimum=1):
    return value if type(value) is int and minimum <= value <= maximum else None


def _text(value, limit=240):
    if (not isinstance(value, str) or len(value) > limit
            or any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') for c in value)
            or re.search(r'://|magnet:', value, re.I)):
        return ''
    return value.strip()


def _names(titles, synonyms=None):
    if not isinstance(titles, dict):
        return []
    values = [titles.get(key) for key in ('title', 'english', 'romaji', 'native')]
    if isinstance(synonyms, list):
        values.extend(synonyms[:16])
    return list(dict.fromkeys(name for value in values if (name := _text(value))))[:17]


def _description(value):
    if not isinstance(value, str):
        return ''
    # AniList's plain description can still contain HTML breaks and entities.
    plain = re.sub(r'<[^<>]*>', ' ', html.unescape(value[:4096]))
    return _text(' '.join(plain.split())[:480], 480)


_SCHEDULE = """
query ($page: Int!, $start: Int!, $end: Int!) {
  Page(page: $page, perPage: 50) {
    pageInfo { hasNextPage }
    airingSchedules(airingAt_greater: $start, airingAt_lesser: $end, sort: TIME) {
      airingAt episode
      media {
        id type isAdult popularity description(asHtml: false)
        title { english romaji native }
        synonyms
      }
    }
  }
}
"""


def catalog(now: int) -> list[dict]:
    """Read a rolling week on either side of now, independent of follows."""
    episodes = {}
    for page in range(1, _PAGES + 1):
        if page > 1:
            time.sleep(2)  # Pace pages even at AniList's reduced 30/minute limit.
        variables = {'page': page, 'start': now - _WEEK - 1, 'end': now + _WEEK + 1}
        body = json.dumps({'query': _SCHEDULE, 'variables': variables}).encode()
        result = _fetch(Request('https://graphql.anilist.co', data=body,
                                headers={'Content-Type': 'application/json'}))
        try:
            batch = result['data']['Page']
            more = batch['pageInfo']['hasNextPage']
            entries = _objects(batch['airingSchedules'], 50)
        except (KeyError, TypeError):
            raise SourceError() from None
        if result.get('errors') or not isinstance(more, bool) or (more and not entries):
            raise SourceError()
        for entry in entries:
            media = entry.get('media')
            if (not isinstance(media, dict) or media.get('type') != 'ANIME'
                    or media.get('isAdult') is not False):
                continue
            names = _names(media.get('title'), media.get('synonyms'))
            identity = _number(media.get('id'))
            episode = _number(entry.get('episode'), 99999)
            air_at = _number(entry.get('airingAt'))
            if not (identity and episode and names and air_at and abs(now - air_at) <= _WEEK):
                continue
            episodes[identity, episode] = {
                'id': str(identity), 'title': names[0], 'aliases': names[1:],
                'episode': episode, 'air_at': air_at,
                'description': _description(media.get('description')),
                'popularity': _number(media.get('popularity')) or 0,
            }
        if not more:
            break
    if more or not episodes:
        raise SourceError()  # Never replace the whole schedule with a partial page set.
    return list(episodes.values())


def _instant(value):
    if value in (None, ''):
        return None
    if not isinstance(value, str) or len(value) > 40:
        raise SourceError()
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if date.tzinfo is not None:
            if date.year == 1:  # AnimeSchedule's null timestamp.
                return None
            if stamp := _number(int(date.timestamp())):
                return stamp
    except (ValueError, OSError, OverflowError):
        pass
    raise SourceError()


def _episode_schedule(videos, now):
    """Keep all bounded dates for approval. Only two hints belong on the phone."""
    if not isinstance(videos, list):
        return {}
    # Long-running shows can easily cross the preview limit. Keep the bounded
    # date check separate, and never treat overflow as an empty schedule.
    if len(videos) > 2048:
        return {'date_overflow': True}
    preview = len(videos) <= 100
    episodes = {}
    for video in videos:
        if not isinstance(video, dict):
            continue
        season = _number(video.get('season'), 999)
        episode = _number(video.get('episode'), 99999)
        try:
            air_at = _instant(video.get('released'))
        except SourceError:
            continue
        if not (season and episode and air_at):
            continue
        key = season, episode
        row = {'season': season, 'episode': episode, 'air_at': air_at,
               'title': _text(video.get('name'), 120) if preview else ''}
        if key in episodes:
            previous = episodes[key]
            if previous['air_at'] != air_at:
                # Keep the disagreement even if a third row repeats a date.
                row['air_at'] = None
            if previous['title'] != row['title']:
                row['title'] = ''
        episodes[key] = row
    if not episodes:
        return {}
    result = {'schedule': [[s, e, row['air_at']] for (s, e), row in episodes.items()]}
    if not preview:
        return result
    ordered = sorted((r for r in episodes.values() if r['air_at'] is not None),
                     key=lambda r: (r['air_at'], r['season'], r['episode']))
    if ordered:
        split = sum(row['air_at'] <= now for row in ordered)
        result['episodes'] = ordered[max(0, split - 1):split + 1]
    return result


def _screen_year(value, kind):
    if isinstance(value, str):
        # An ongoing series can end in a dash with no final year.
        pattern = r'([0-9]{4})(?:[–-]([0-9]{4})?)?' if kind == 'series' else r'([0-9]{4})'
        match = re.fullmatch(pattern, value)
        if not match:
            return None
        value = int(match[1])
        if kind == 'series' and match[2] and not value <= int(match[2]) <= 2100:
            return None
    return _number(value, 2100, minimum=1870)


def screen(kind: str) -> list[dict]:
    """Cinemeta popular titles. Discard remote images, trailers and links."""
    if not isinstance(kind, str) or kind not in _SCREEN_URLS:
        raise SourceError()
    result = _fetch(Request(_SCREEN_URLS[kind]))
    if not isinstance(result, dict) or result.get('error'):
        raise SourceError()
    now = int(time.time())
    rows = {}
    for entry in _objects(result.get('metas'), 100):
        identity = entry.get('id')
        title = _text(entry.get('name'), 160)
        year = _screen_year(entry.get('releaseInfo', entry.get('year')), kind)
        if (entry.get('type') != kind or not isinstance(identity, str)
                or not re.fullmatch('tt[0-9]{7,10}', identity) or identity in rows
                or not title or not year or entry.get('isAdult') or entry.get('adult')):
            continue
        genres = entry.get('genres')
        names = [_text(g, 32) for g in genres[:16]] if isinstance(genres, list) else []
        if any(name.casefold() == 'adult' for name in names):
            continue
        row = {'id': identity, 'kind': kind, 'title': title, 'year': year,
               'description': _description(entry.get('description')),
               'genres': list(dict.fromkeys(g for g in names if g))[:4]}
        if kind == 'series':
            row.update(_episode_schedule(entry.get('videos'), now))
        rows[identity] = row
    if not rows:
        raise SourceError()
    return list(rows.values())


def subs(token: str, now: int, *, offsets=(-1, 0, 1)) -> list[dict]:
    """Read English sub estimates only. The sub endpoint also returns raw entries."""
    if not isinstance(token, str) or not re.fullmatch(r'[!-~]{1,4096}', token):
        raise SourceError()
    estimates = []
    for offset in offsets:
        anchor = now + offset * _WEEK
        year, week, _ = datetime.fromtimestamp(anchor, timezone.utc).isocalendar()
        url = f'https://animeschedule.net/api/v3/timetables/sub?year={year}&week={week}&tz=UTC'
        request = Request(url, headers={'Authorization': 'Bearer ' + token})
        entries = _objects(_fetch(request), 1000)
        # An empty week or a broken sub record could silently clear a known
        # delay. Let the caller retain its entire previous snapshot instead.
        if not entries:
            raise SourceError()
        for entry in entries:
            if entry.get('airType') in ('raw', 'dub'):
                continue
            if entry.get('airType') != 'sub':
                raise SourceError()
            names = _names(entry)
            last = _number(entry.get('episodeNumber'), 99999, minimum=0)
            lower = entry.get('subtractedEpisodeNumber')
            first = _number(lower, 99999, minimum=0) if lower is not None else last
            date = _instant(entry.get('episodeDate'))
            until = _instant(entry.get('delayedUntil'))
            if not names or last is None or first is None or first > last or not (date or until):
                raise SourceError()
            first = first or last
            if not last or last - first >= 50:  # Unnumbered events and large batches.
                continue
            if abs(now - (date or until)) > _WEEK:
                continue
            delayed = (entry.get('airingStatus') == 'delayed-air' or entry.get('status') == 'Delayed'
                       or bool(until and (not date or until > date)))
            for episode in range(first, last + 1):
                estimates.append({'title': names[0], 'aliases': names[1:], 'episode': episode,
                                  'sub_at': max(date or 0, until or 0), 'delayed': delayed})
                if len(estimates) > 3000:
                    raise SourceError()
    return estimates


def releases() -> list[dict]:
    """Keep v1 hashes and display metadata only, including conflicts for review."""
    feed = _fetch(Request('https://feed.animetosho.org/json'))
    rows = []
    for entry in _objects(feed, 500):
        digest = entry.get('info_hash')
        title = _text(entry.get('title'), 512)
        published = _number(entry.get('timestamp'))
        if (not title or not published or not isinstance(digest, str)
                or not re.fullmatch('[a-fA-F0-9]{40}', digest)):
            continue
        row = {'hash': digest.lower(), 'title': title, 'published': published,
               'seeders': _number(entry.get('seeders'), minimum=0)}
        size = _number(entry.get('total_size'), 2**53 - 1)
        if size:
            row['size'] = size
        rows.append(row)
    if not rows:
        raise SourceError()
    return rows
