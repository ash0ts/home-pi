"""Match untrusted release names to catalog episodes for owner review.

No file inspection takes place here. A positive result only means the name
looks like a single episode. The caller owns freshness, air times and approval.
"""
from collections import defaultdict
import re
import unicodedata


def _words(text):
    return re.sub(r'[\W_]+', ' ', unicodedata.normalize('NFKC', text).casefold()).strip()


def normalize_title(text: str) -> str:
    """Provide comparable title keys. Ignore empty keys and check for collisions."""
    # Respect seasons. Never strip a sequel, cour or part from a title.
    def season(match):
        return 'season ' + str(int(match.group(1) or match.group(2)))

    return re.sub(r'\b(?:(?:s|season )([0-9]{1,2})|([0-9]{1,2})(?:st|nd|rd|th) season)\b',
                  season, _words(text))


_GROUP = re.compile(r'^\[([^\[\]]{1,64})\]\s*')
_NUMBER = re.compile(r'([0-9]{1,5})(?:v([1-9][0-9]?))?$', re.I)
_PREFIX = re.compile(r'[ ._-](s[0-9]{1,2})?(?:e|ep|episode|#)$', re.I)


def _parse(title):
    """Peel off only known wrappers. Require the episode at the end of the name."""
    if not 1 <= len(title) <= 512 or any(unicodedata.category(c) in ('Cf', 'Cc', 'Cs') for c in title):
        return None
    body = unicodedata.normalize('NFKC', title).strip().replace('–', '-').replace('—', '-')
    group = _GROUP.match(body)
    if group:
        body = body[group.end():]
    body = re.sub(r'\.(?:mkv|mp4|m4v|mov|webm|avi|ts|m2ts)$', '', body, flags=re.I).rstrip()
    tags = []
    end = len(body)
    while end and body[end - 1] in '])':
        closing = body[end - 1]
        start = body.rfind('[' if closing == ']' else '(', 0, end)
        if start < 0:
            return None
        tag = body[start + 1:end - 1].strip()
        if not tag or closing in tag or (tag.isdecimal() and len(tag) < 3):
            return None  # Malformed wrapper or another possible episode number.
        tags.append(tag)
        end = start
        while end and body[end - 1].isspace():
            end -= 1
    body = body[:end]

    number = _NUMBER.search(body)
    if not number or not number.start() or int(number[1]) == 0:
        return None
    stem = body[:number.start()]
    prefix = _PREFIX.search(stem.rstrip())
    if prefix:
        stem = stem[:prefix.start()] + ' ' + (prefix[1] or '')
    elif stem[-1] not in ' ._-' or re.search(r'[0-9][.-]$', stem):
        return None  # Continued number, decimal episode, or range.
    return (normalize_title(stem), int(number[1]), int(number[2] or 1),
            group[1].strip() if group else '', ' '.join(reversed(tags)))


_QUALITY = {'1080p': 4, '720p': 3, '2160p': 2, '480p': 1, 'Unknown': 0}
_SUBS = {'Japanese + English listed': 2, 'English listed': 1, 'Unconfirmed': 0}


def _labels(group, tags):
    words = _words(tags)
    resolutions = {height + 'p' for height in re.findall(
        r'\b(?:[0-9]{3,4}x)?(480|720|1080|2160)p?\b', words)}
    if '4k' in words.split():
        resolutions.add('2160p')
    quality = next(iter(resolutions)) if len(resolutions) == 1 else 'Unknown'
    japanese = re.search(r'\b(?:ja|jp|jpn|japanese)\b', words)
    english = re.search(r'\b(?:en|eng|english)\b', words)
    english_subs = re.search(r'\b(?:en|eng|english) ?(?:full )?(?:subs?|subtitles?|subbed)\b', words)
    subtitles = 'Unconfirmed'
    if english_subs or (english and japanese and 'audio' not in words.split()):
        subtitles = 'Japanese + English listed' if japanese else 'English listed'
    # A leading bracket may contain a warning in place of a release group.
    warnings = _words(group) + ' ' + words
    reason = ''
    if (len(resolutions) > 1 or re.search(
            r'\b(?:batch|pack|complete|collection|extras?|movie|recap|preview|part|cour|season|episodes?|'
            r'(?:ova|oad|specials?|sp|op|ed|ncop|nced)\d*|s\d+|(?:s\d+)?ep?\d+(?:v\d+)?)\b',
            warnings) or re.search(r'\b\d{1,5}\s*(?:[-~&+/]|to)\s*\d{1,5}\b', tags, re.I)):
        reason = 'Conflicting quality, season or episode labels'
    elif (re.search(r'\b(?:raws?|unsubbed|subless|signs?|songs?|s s|'
                    r'no ?(?:(?:en|eng|english) )?(?:subs?|subtitles?)|no (?:ja|jp|jpn|japanese) audio)\b',
                    words) or _words(group) in {'raw', 'raws', 'signs only', 'no subs'}):
        reason = 'Missing or partial subtitles'
    elif (re.search(r'\b(?:(?:eng|english) ?audio only|dub ?only)\b', warnings)
          or (re.search(r'\b(?:eng|english)?(?:dubs?|dubbed)\b', warnings) and not (japanese and english_subs))):
        reason = 'Dub without clear Japanese audio and English subtitles'
    return quality, subtitles if not reason else 'Unconfirmed', reason


def _unique(releases):
    # Never let the feed order select between conflicting descriptions of one
    # torrent, even if only one of those descriptions matches the catalog.
    by_hash = defaultdict(list)
    for release in releases:
        key = release['hash']
        if re.fullmatch('[a-f0-9]{40}', key):
            by_hash[key].append(release)
    for copies in by_hash.values():
        sizes = {r['size'] for r in copies if 'size' in r}
        if len(sizes) > 1 or len({r['title'] for r in copies}) != 1:
            continue
        # Preserve the earliest posting and most conservative availability.
        row = {k: copies[0][k] for k in ('hash', 'title')}
        row['published'] = min(r['published'] for r in copies)
        # A later sample may omit the size or seeder count. Only use counts
        # reported when the hash was last seen, even across size variants.
        latest = max((r.get('last_seen', 0) for r in copies), default=0)
        if latest:
            row['last_seen'] = latest
        row['seeders'] = min((r['seeders'] for r in copies if r.get('last_seen', 0) == latest
                              and r['seeders'] is not None), default=None)
        if sizes:
            row['size'] = sizes.pop()
        yield row


def matches(shows, releases, preferences) -> list[dict]:
    """Return ranked candidates per followed episode, including review holds."""
    owners = defaultdict(set)
    episodes = defaultdict(dict)
    for show in shows:
        identity = show['id']
        pref = preferences.get(identity, {})
        alias = normalize_title(pref.get('alias', ''))
        names = {normalize_title(t) for t in [show['title'], *show['aliases']]} | {alias}
        for name in names - {''}:
            owners[name].add(identity)
            if identity in preferences:
                # An explicit alternate title can use absolute numbering while
                # releases under the catalog title still start at episode one.
                offset = pref.get('offset', 0) if not pref.get('alias') or alias == name else 0
                episodes[name, show['episode'] + offset][identity] = show

    rows = []
    for release in _unique(releases):
        parsed = _parse(release['title'])
        if not parsed:
            continue
        name, number, revision, group, tags = parsed
        candidates = episodes.get((name, number))
        if not candidates or len(candidates) != 1:
            # A hash that could name multiple followed episodes belongs to none.
            continue
        quality, subtitles, warning = _labels(group, tags)
        identity, show = next(iter(candidates.items()))
        if len(owners[name]) != 1:
            warning = 'Title shared by several catalog entries'
        elif show.get('unresolved'):
            warning = 'Conflicting sub estimates'
        elif show.get('delayed'):
            warning = 'Episode delayed'
        elif release['seeders'] == 0:
            warning = 'No seeders reported'
        rows.append(dict(release, id=identity, episode=show['episode'], group=group, quality=quality,
                         subtitles=subtitles, revision=revision, eligible=not warning, reason=warning))

    def rank(row):
        group = preferences[row['id']].get('group', '')
        preferred = group and group.casefold() == row['group'].casefold()
        return (row['id'], -row['episode'], not row['eligible'], not preferred,
                -_SUBS[row['subtitles']], -_QUALITY[row['quality']], -row['revision'],
                -(row['seeders'] or 0), -row['published'], row['hash'])

    return sorted(rows, key=rank)
