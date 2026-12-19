"""Fictional showRSS entries delivered by a fake HTTP transport."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.request import AbstractHTTPHandler

from test_anime_sources import response

APP = Path(__file__).resolve().parents[1] / 'modules/anime/app'
with patch.object(sys, 'path', [str(APP), *sys.path]):
    import show_feed


HASH = 'Ab' * 20
TITLE = 'Line of Light'
RAW = 'Line of Light S03E07 1080p WEB h264 GROUP'
CLAIM = 'Line of Light 3x07 Signals 1080p'
DATE = 'Fri, 18 Dec 2026 14:30:00 +0100'


def entry(raw=RAW, display=CLAIM, name=TITLE, digest=HASH, date=DATE, extra=''):
    return (f'<item><title>{display}</title><pubDate>{date}</pubDate>'
            f'<tv:show_name>{name}</tv:show_name><tv:raw_title>{raw}</tv:raw_title>'
            f'<tv:info_hash>{digest}</tv:info_hash><tv:external_id>1234</tv:external_id>'
            '<link>magnet:?xt=ignored</link><enclosure url="https://example.invalid/private"/>'
            f'{extra}</item>')


def rss(body):
    return f'<rss version="2.0" xmlns:tv="https://showrss.info"><channel>{body}</channel></rss>'.encode()


class ShowFeedTests(unittest.TestCase):
    def setUp(self):
        transport = patch.object(AbstractHTTPHandler, 'do_open')
        self.http = transport.start()
        self.addCleanup(transport.stop)

    def test_public_fixed_feed_contains_only_display_data_and_a_hash(self):
        self.http.return_value = response(b'<?xml version="1.0" encoding="UTF-8"?>' + rss(entry()))
        self.assertEqual(show_feed.latest(), [
            dict(title=RAW, name=TITLE, year=None, season=3, episode=7, quality='1080p',
                 hash=HASH.lower(), seeders=None, size=None,
                 published=int(datetime(2026, 12, 18, 13, 30, tzinfo=timezone.utc).timestamp()))])
        self.http.assert_called_once()
        request = self.http.call_args.args[1]
        self.assertEqual(request.full_url, 'https://showrss.info/other/all.rss')
        self.assertEqual(request.get_header('Accept'), 'application/rss+xml')
        self.assertFalse(request.has_header('Authorization'))
        self.assertFalse(request.has_proxy())
        self.assertIsNone(request.data)
        self.assertLessEqual(request.timeout, 10)

    def test_optional_year_escaped_text_and_conflicting_releases_retained(self):
        variant = entry(raw='Line.of.Light.2024.S03E07.720p.WEB-DL.x265-TEAM.mkv',
                        display=TITLE + ' (2024) 03x07 Signals 720p', name=TITLE + ' (2024)')
        second = entry(raw='Line of Light 2023 S03E07 1080p HEVC x265 GROUP')
        third = entry(raw='A &amp; B S1E2', display='A &amp; B 1x02', name='A &amp; B')
        self.http.return_value = response(rss(variant + second + third))
        rows = show_feed.latest()
        self.assertEqual([r['hash'] for r in rows], [HASH.lower()] * 3)
        self.assertEqual([(r['name'], r['year'], r['quality']) for r in rows],
                         [(TITLE, 2024, '720p'), (TITLE, 2023, '1080p'), ('A & B', None, '')])

    def test_reject_inconsistent_titles_dates_and_ambiguous_or_unsafe_releases(self):
        invalid = [entry(display=CLAIM.replace('3x07', label)) for label in
                   ('2x07', '3x08', '3x07-08', '3x07 E08', '3x07 to 09', '3x07 complete', '3x07 3x08',
                    '3x07 S03E08', '2026.10.08')]
        invalid += [entry(raw=RAW.replace('S03E07', label)) for label in
                    ('S03E07E08', 'S03E07-08', 'S03E07.5', 'S03E07.PACK', 'S03E08', 'S03', 'Season 3')]
        invalid += [entry(raw=RAW + suffix) for suffix in
                    ('.exe', '.sample', '.zip', '.720p', ' magnet:?secret', ' https://example.invalid')]
        invalid += [entry(raw=RAW.replace('GROUP', suffix)) for suffix in
                    ('EP08', 'episode08', 'Trailer', 'ZIP', 'rar', 'exe', 'apk')]
        invalid += [entry(raw='Other.Show.S03E07.1080p'), entry(raw=RAW.replace('GROUP', 'EXTRAS')),
                    entry(display=CLAIM.replace('1080p', '720p')), entry(raw=RAW + '\u202e'),
                    entry(name='Other'), entry(digest='a' * 39), entry(digest='z' * 40),
                    entry(date='yesterday'), entry(date=DATE[:-6]), entry(date=''),
                    entry(extra='<tv:info_hash>' + HASH + '</tv:info_hash>'),
                    entry(raw='<text>' + RAW + '</text>'), entry(raw='A' * 241)]
        self.http.return_value = response(rss(''.join(invalid) + entry()))
        self.assertEqual([r['title'] for r in show_feed.latest()], [RAW])

    def test_malformed_empty_oversized_and_entity_documents_fail_closed(self):
        valid = rss(entry())
        for data in (b'', rss(''), rss(entry() * 151), rss(entry(digest='bad')), b'<html/>',
                     valid.replace(b'showrss.info', b'example.invalid'), valid[:-7], b'\xff' + valid,
                     b'<!DOCTYPE rss SYSTEM "https://example.invalid/private">' + valid,
                     b'<!DOCTYPE rss [<!ENTITY test "sample">]>' + valid,
                     b'<?xml version="1.0" encoding="ISO-8859-1"?>' + valid,
                     valid.decode().encode('utf-16'), b' ' * show_feed.sources._LIMIT + valid):
            self.http.reset_mock()
            self.http.return_value = response(data)
            with self.assertRaises(show_feed.sources.SourceError) as error:
                show_feed.latest()
            self.http.assert_called_once()
            self.assertNotIn('private', str(error.exception))
        self.http.reset_mock()
        self.http.return_value = response(valid, status=307)
        with self.assertRaises(show_feed.sources.SourceError):
            show_feed.latest()
        self.http.assert_called_once()
