"""Recent WEBTOON chapter links. The bridge fetches only the publisher's RSS."""
import re
from urllib.request import Request
from xml.etree import ElementTree

import sources


_HOST = 'https://www.webtoons.com'
_SERIES = re.compile(
    r'https://(?i:(?:www\.|m\.)?webtoons\.com)'
    r'(/[a-z]{2}/[a-z0-9-]{1,64}/[a-z0-9-]{1,160})/list\?title_no=([1-9][0-9]{0,9})',
    re.ASCII)
_LIMIT = 50


def series(url):
    """Recognize an exact series bookmark without resolving or visiting it."""
    match = _SERIES.fullmatch(url) if isinstance(url, str) else None
    if match:
        return f'{_HOST}{match[1]}/list?title_no={match[2]}'
    return None


def _field(node, name):
    values = node.findall(name)
    if len(values) != 1 or len(values[0]) or not values[0].text:
        raise ValueError()
    return values[0].text


def _rows(url, items):
    if not 1 <= len(items) <= _LIMIT:
        raise ValueError()
    prefix, query = url.split('/list?')
    viewer = re.compile(re.escape(prefix) + r'/[a-z0-9-]{1,160}/viewer\?' +
                        re.escape(query) + r'&episode_no=([1-9][0-9]{0,9})')
    rows = {}
    for item in items:
        title = sources._text(item.get('title'), 140)
        link = item.get('url')
        match = viewer.fullmatch(link) if isinstance(link, str) else None
        if not title or '<' in title or '>' in title or not match:
            raise ValueError()
        number = int(match[1])
        if number in rows:
            raise ValueError()
        rows[number] = dict(number=number, title=title, url=link)
    return [rows[number] for number in sorted(rows, reverse=True)]


def valid_reply(url, rows):
    """Recheck clickable links and publisher IDs at the private socket boundary."""
    if not 1 <= len(rows) <= _LIMIT or not all(
            isinstance(row, dict) and type(row.get('number')) is int for row in rows):
        return False
    try:
        return rows == _rows(url, rows)
    except ValueError:
        return False


def latest(url):
    match = _SERIES.fullmatch(url) if isinstance(url, str) else None
    if not match or url != series(url):
        raise ValueError()
    feed = f'{_HOST}{match[1]}/rss?title_no={match[2]}'
    data = sources._read(Request(feed), 'application/rss+xml')
    try:
        xml = data.decode('utf-8-sig')
        if '\0' in xml or re.search(r'<!\s*(?:DOCTYPE|ENTITY)', xml, re.I):
            raise ValueError()
        declared = re.match(r'<\?xml\s[^?]*\bencoding\s*=\s*["\']([^"\']+)', xml, re.I)
        if declared and declared[1].lower() != 'utf-8':
            raise ValueError()
        root = ElementTree.fromstring(xml)
        channels = root.findall('channel')
        if (root.tag != 'rss' or root.get('version') != '2.0' or len(channels) != 1
                or _field(channels[0], 'link') != url):
            raise ValueError()
        items = channels[0].findall('item')
        if len(items) > _LIMIT:
            raise ValueError()
        return _rows(url, [dict(title=_field(item, 'title'), url=_field(item, 'link')) for item in items])
    except (ValueError, ElementTree.ParseError):
        raise sources.SourceError() from None
