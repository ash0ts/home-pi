"""Reduce one owner-supplied magnet to a candidate for local review.

Display names and resolution labels are unverified claims. No tracker, URL
or other magnet parameter is needed to identify a movie or a TV episode.
"""
import base64
from functools import lru_cache
import re
import unicodedata
from urllib.parse import parse_qsl


_MAGNET_ERROR = 'Paste one magnet with a single v1 BitTorrent hash.'
_NAME_ERROR = 'Use a single, plain release name of up to 240 characters.'
_MATCH_ERROR = 'Save the title first. Include the movie year or a single TV episode such as S02E03.'
_BTIH = re.compile(r'urn:btih:([0-9a-f]{40}|[a-z2-7]{32})', re.I | re.ASCII)
_EPISODE = re.compile(r's([0-9]{1,2})e([0-9]{1,3})')
_QUALITY = {'480p': '480p', '576p': '576p', '720p': '720p', '1080p': '1080p',
            '2160p': '2160p', '4k': '2160p', '1280x720': '720p',
            '1920x1080': '1080p', '3840x2160': '2160p'}
# Strip only known suffixes. In particular, an arbitrary trailing number,
# second episode, season pack, sample, archive or executable is never a tag.
_TAGS = re.compile(
    r'(?:(?:^| )(?:' + '|'.join(_QUALITY) +
    r'|web(?: ?dl| ?rip)?|blu ?ray|b[dr]rip|dvd(?:rip)?|hdtv|uhd|remux'
    r'|x26[45]|h ?26[45]|hevc|avc|av1|(?:8|10|12) ?bit|hdr(?:10)?|sdr|dv'
    r'|(?:aac|ac3|eac3|dts|ddp?|truehd|flac|opus)(?: ?[257] [01])?|atmos'
    r'|eng|english|multi|dual audio|subs|subbed|proper|repack))*')


def title_key(text):
    return re.sub(r'[\W_]+', ' ', unicodedata.normalize('NFKC', text).casefold()).strip()


@lru_cache(maxsize=256)  # Recheck a whole list of imports against up to 200 saved titles.
def _title_words(text):
    return title_key(text).split()


def _release(title):
    if not isinstance(title, str) or len(title) > 240 or not title.isprintable() or not title.strip():
        raise ValueError(_NAME_ERROR)
    normalized = unicodedata.normalize('NFKC', title).casefold()
    if re.search(r'[<>/\\?=]|(?:magnet|https?|ftp|file|javascript|data):|www\.|%[0-9a-f]{2}', normalized):
        raise ValueError(_NAME_ERROR)
    words = title_key(re.sub(r'\.(?:mkv|mp4|m4v|mov|webm|avi|ts|m2ts)$', '', normalized.strip())).split()
    resolutions = {_QUALITY[word] for word in words if word in _QUALITY}
    if len(resolutions) > 1:
        raise ValueError('Choose a release with a single resolution.')
    return words, next(iter(resolutions), '')


def parse_magnet(magnet, name=''):
    """Accept one exact topic and one display name, never a name override."""
    if (not isinstance(magnet, str) or not isinstance(name, str) or len(magnet) > 6144
            or not magnet.isprintable() or magnet[:8].lower() != 'magnet:?'
            or '#' in magnet or re.search(r'%(?![0-9a-fA-F]{2})', magnet)):
        raise ValueError(_MAGNET_ERROR)
    try:
        fields = parse_qsl(magnet[8:], strict_parsing=True, keep_blank_values=True,
                           errors='strict', max_num_fields=64)
    except ValueError:
        raise ValueError(_MAGNET_ERROR) from None
    saved = {}
    for key, value in fields:
        key = key.lower()
        if (not re.fullmatch(r'[a-z0-9._-]+', key) or key.startswith(('xt.', 'dn.'))
                or key in saved or not value.isprintable()):
            raise ValueError(_MAGNET_ERROR)
        if key in ('xt', 'dn'):
            saved[key] = value
    topic = _BTIH.fullmatch(saved.get('xt', ''))
    if not topic:
        raise ValueError(_MAGNET_ERROR)
    digest = topic[1]
    if len(digest) == 32:
        digest = base64.b32decode(digest.upper()).hex()
    if name and 'dn' in saved:
        raise ValueError('This magnet already includes a release name. Leave the name field empty.')
    title = saved.get('dn', name)
    _, quality = _release(title)
    return {'hash': digest.lower(), 'title': title.strip(), 'quality': quality}


def identify(release_title, shelf):
    """Find exactly one saved title. A series year always means its premiere."""
    words, _ = _release(release_title)
    matches = []
    for identity, item in shelf.items():
        title = _title_words(item['title'])
        if not title or words[:len(title)] != title:
            continue
        tags = words[len(title):]
        season = episode = 0
        if tags and tags[0] == str(item['year']):
            tags.pop(0)
        elif item['kind'] != 'series':
            continue
        if item['kind'] == 'series':
            number = _EPISODE.fullmatch(tags.pop(0)) if tags else None
            if not number:
                continue
            season, episode = map(int, number.groups())
            if not season or not episode:
                continue
        elif item['kind'] != 'movie':
            continue
        if _TAGS.fullmatch(' '.join(tags)):
            matches.append({'id': identity, 'season': season, 'episode': episode})
    if len(matches) != 1:
        if matches:
            raise ValueError('Several saved titles match. Include the year or remove duplicate titles.')
        raise ValueError(_MATCH_ERROR)
    return matches[0]
