"""Read the public showRSS list. Never follow an item, enclosure or tracker."""
from email.utils import parsedate_to_datetime
import re
from urllib.request import Request
from xml.etree import ElementTree

import screen_match
import sources


_LATEST = 'https://showrss.info/other/all.rss'
_TV = '{https://showrss.info}'
_RAW = re.compile(r'\bs([0-9]{1,2})e([0-9]{1,3})\b', re.I | re.ASCII)
_DISPLAY = re.compile(r'\b([0-9]{1,2})x([0-9]{1,3})\b', re.I | re.ASCII)
_RANGE = re.compile(r'\s*(?:(?:[-+&/]|to\b)\s*[ex]?\d|[ex]\d+\b|(?:pack|complete|batch)\b)', re.I)
_VIDEO = re.compile(r'\.(?:mkv|mp4|m4v|avi|webm|mov|ts|m2ts)$', re.I | re.ASCII)
# Some releases end in "h264 GROUP". Remove only the group after a codec.
_GROUP = re.compile(r'\b([xh][. ]?26[45]|av1|hevc)[ -]'
                    r'(?!s[0-9]|e(?:p(?:isode)?)?[0-9]|pack|complete|sample|extra|special|part|batch|multi|trailer)'
                    r'(?!(?:exe|rar|zip|msi|apk|dmg|iso|bat|cmd|scr|torrent|tar|gz|srt|ass)$)'
                    r'[a-z][a-z0-9]{1,19}$', re.I | re.ASCII)


def _field(item, tag, limit=240):
    nodes = item.findall(tag)
    if len(nodes) != 1 or len(nodes[0]):
        return ''
    return sources._text(nodes[0].text, limit)


def _entry(item):
    digest = _field(item, _TV + 'info_hash', 40)
    raw = _field(item, _TV + 'raw_title')
    name = _field(item, _TV + 'show_name', 160)
    display = _field(item, 'title')
    if not re.fullmatch(r'[a-fA-F0-9]{40}', digest) or not name or not display.startswith(name + ' '):
        return None

    # The display and release have independent episode labels. Ignore daily
    # dates, ranges and specials instead of inventing a season or episode.
    label = display[len(name) + 1:]
    number = _DISPLAY.match(label)
    marker = _RAW.search(raw)
    if (not number or not marker or len(_DISPLAY.findall(label)) != 1 or _RAW.search(label)
            or _RANGE.match(label[number.end():]) or len(_RAW.findall(raw)) != 1):
        return None
    season, episode = map(int, number.groups())
    if not season or not episode or tuple(map(int, marker.groups())) != (season, episode):
        return None
    year = None
    if match := re.fullmatch(r'(.+) \(([0-9]{4})\)', name):
        name, year = match[1], int(match[2])
    elif screen_match.title_key(raw[:marker.start()]) != screen_match.title_key(name):
        # The raw prefix sometimes includes the premiere year alone.
        if match := re.search(r'\b([0-9]{4})[. )]+$', raw[:marker.start()]):
            year = int(match[1])
    if year is not None and not 1870 <= year <= 2100:
        return None
    try:
        _, quality = screen_match._release(raw)
        _, claimed = screen_match._release(display)
        if (claimed and quality and claimed != quality) or 'urn:' in raw.lower() or 'urn:' in display.lower():
            return None
        # Reuse manual imports' full-title, season, episode and suffix rules.
        bare = _GROUP.sub(r'\1', _VIDEO.sub('', raw))
        parsed = screen_match.identify(bare, {'show': dict(kind='series', title=name, year=year)})
        if (parsed['season'], parsed['episode']) != (season, episode):
            return None
        date = parsedate_to_datetime(_field(item, 'pubDate', 64))
        if date.tzinfo is None:
            return None
        published = sources._number(int(date.timestamp()))
    except (ValueError, OSError, OverflowError):
        return None
    if not published:
        return None
    return dict(title=raw, name=name, year=year, season=season, episode=episode,
                quality=quality, hash=digest.lower(), published=published, seeders=None, size=None)


def latest():
    data = sources._read(Request(_LATEST), 'application/rss+xml')
    try:
        # Decode once before checking declarations. XML must never choose
        # another encoding, load external resources or expand custom entities.
        xml = data.decode('utf-8-sig')
        if '\0' in xml or re.search(r'<!\s*(?:DOCTYPE|ENTITY)', xml, re.I):
            raise sources.SourceError()
        declared = re.match(r'<\?xml\s[^?]*\bencoding\s*=\s*["\']([^"\']+)', xml, re.I)
        if declared and declared[1].lower() != 'utf-8':
            raise sources.SourceError()
        root = ElementTree.fromstring(xml)
    except (ValueError, ElementTree.ParseError):
        raise sources.SourceError() from None
    items = root.findall('channel/item')
    if root.tag != 'rss' or len(root.findall('channel')) != 1 or not 1 <= len(items) <= 150:
        raise sources.SourceError()
    rows = [row for item in items if (row := _entry(item))]
    if not rows:
        raise sources.SourceError()
    return rows
