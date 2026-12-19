"""Synthetic publisher feeds, a fake transport and an in-process VPN bridge."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.request import AbstractHTTPHandler

from test_anime_sources import response

APP = Path(__file__).resolve().parents[1] / 'modules/anime/app'
with patch.object(sys, 'path', [str(APP), *sys.path]):
    import bridge
    import bridge_client as client
    import chapters


PREFIX = 'https://www.webtoons.com/en/fantasy/test-series'
SERIES = PREFIX + '/list?title_no=1234'
FEED = PREFIX + '/rss?title_no=1234'
VIEWER = PREFIX + '/part-1/viewer?title_no=1234&episode_no='


def item(link=VIEWER + '1', title='Part 1', extra=''):
    return (f'<item><title>{title}</title><link><![CDATA[{link}]]></link>{extra}'
            '<description><![CDATA[<img src="https://elsewhere.invalid/">]]></description></item>')


def rss(body, channel=SERIES):
    return f'<rss version="2.0"><channel><link>{channel}</link>{body}</channel></rss>'.encode()


class ChapterTests(unittest.TestCase):
    def setUp(self):
        transport = patch.object(AbstractHTTPHandler, 'do_open')
        self.http = transport.start()
        self.addCleanup(transport.stop)

    def test_only_exact_public_series_bookmarks_qualify(self):
        for host in ('www.webtoons.com', 'm.webtoons.com', 'webtoons.com', 'WWW.WEBTOONS.COM'):
            self.assertEqual(chapters.series(SERIES.replace('www.webtoons.com', host)), SERIES)
        for candidate in (None, [], 1, {}, '', FEED, VIEWER + '1', SERIES + '\n', SERIES + '#',
                          SERIES + '&token=private', SERIES + '&title_no=1234', SERIES + '1234567',
                          SERIES.replace('1234', '0'), SERIES.replace('1234', '１２３４'),
                          SERIES.replace('https:', 'http:'), SERIES.replace('www.', 'user:pw@'),
                          SERIES.replace('.com', '.com:443'), SERIES.replace('.com', '.com.example.org'),
                          SERIES.replace('www.', 'private.'), SERIES.replace('www.', 'www%2e'),
                          SERIES.replace('/en/', '/en/../'), SERIES.replace('/en/', '/en/%2f/'),
                          SERIES.replace('/en/', '/en//'), SERIES.replace('fantasy', 'a' * 65),
                          SERIES.replace('test-series', 'a' * 161)):
            with self.subTest(candidate=candidate):
                self.assertIsNone(chapters.series(candidate))
        self.http.assert_not_called()

    def test_only_rss_crosses_the_vpn_and_only_selected_chapter_fields_return(self):
        link = PREFIX + '/season-2-episode-3/viewer?title_no=1234&episode_no=10'
        body = item() + item(link, 'Season 2, Ep. 3 &amp; Extra', '<enclosure url="file:///private"/>')
        self.http.return_value = response(b'<?xml version="1.0" encoding="UTF-8"?>' + rss(body))
        with patch.object(bridge, 'vpn_ready', return_value=True), patch.object(
                client, '_call', side_effect=lambda action, **kw: bridge.dispatch(dict(action=action, **kw))) as rpc:
            self.assertEqual(client.chapters(SERIES), [
                dict(title='Season 2, Ep. 3 & Extra', url=link, number=10),
                dict(title='Part 1', url=VIEWER + '1', number=1)])
            rpc.assert_called_once_with('chapters', url=SERIES)
        self.http.assert_called_once()
        req = self.http.call_args.args[1]
        self.assertEqual(req.full_url, FEED)
        self.assertEqual(req.get_method(), 'GET')
        self.assertLessEqual(req.timeout, 8)
        self.assertEqual(req.get_header('Accept'), 'application/rss+xml')
        self.assertFalse(req.has_proxy() or req.has_header('Authorization') or req.has_header('Cookie'))

    def test_vpn_required_with_no_extra_arguments_or_noncanonical_targets(self):
        with patch.object(bridge, 'vpn_ready', return_value=True) as ready, patch.object(client, '_call') as rpc:
            for value in (None, ['private'], 'https://example.invalid/', FEED, SERIES.replace('www.', 'm.')):
                with self.assertRaises(client.SourceError):
                    client.chapters(value)
                with self.assertRaises(ValueError):
                    bridge.dispatch(dict(action='chapters', url=value))
            rpc.assert_not_called()
            for field in ('notes', 'id', 'title', 'token', 'query'):
                with self.assertRaises(ValueError):
                    bridge.dispatch({'action': 'chapters', 'url': SERIES, field: 'private'})
            ready.return_value = False
            with self.assertRaises(bridge.sources.SourceError):
                bridge.dispatch(dict(action='chapters', url=SERIES))
        self.http.assert_not_called()
        body = json.dumps(dict(action='chapters', url=SERIES)).encode()
        with patch.object(bridge.subprocess, 'run', side_effect=subprocess.TimeoutExpired('worker', 12)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                bridge.bounded_call(body)
            self.assertEqual(run.call_args.kwargs['timeout'], 12)
            self.assertEqual(run.call_args.kwargs['input'], body)
            self.assertNotIn(SERIES, str(run.call_args.args))

    def test_mismatched_series_or_one_unsafe_item_rejects_the_whole_response(self):
        link = VIEWER + '2'
        for bad in (item(), item(link.replace('1234', '1235')), item(link.replace('test-series', 'other')),
                    item(link.replace('/en/', '/es/')), item(link.replace('www.', 'm.')),
                    item(link.replace('https:', 'http:')), item(link.replace('.com', '.com@elsewhere.invalid')),
                    item(link.replace('part-1', '..')), item(link.replace('part-1', 'part%2f1')),
                    item(link + '#private'), item(link + '&auth=secret'), item(VIEWER), item(VIEWER + '0'),
                    item(VIEWER + '0002'), item(VIEWER + '٢'), item(VIEWER + '1' * 11),
                    item(link, ''), item(link, 'a' * 141), item(link, 'text\u202e'), item(link, 'magnet:private'),
                    item(link, '<b>Title</b>'), item(link, '&lt;img onerror=private&gt;'),
                    item(link, extra='<title>Other</title>'), item(link, extra='<link>other</link>')):
            with self.subTest(bad=bad):
                self.http.return_value = response(rss(item() + bad))
                with self.assertRaises(bridge.sources.SourceError):
                    chapters.latest(SERIES)

    def test_malformed_oversized_entity_documents_and_redirects_fail_closed(self):
        valid = rss(item())
        for data in (b'', b'<html/>', b'\xff' + valid, valid[:-6], rss(''), rss(item(), SERIES + '9'),
                     rss(item(), SERIES + '</link><link>' + SERIES),
                     valid.replace(b'</rss>', b'<channel/></rss>'), valid.replace(b'2.0', b'1.0'),
                     rss(''.join(item(VIEWER + str(n)) for n in range(1, 52))),
                     b'<!DOCTYPE rss SYSTEM "https://example.invalid/private">' + valid,
                     b'<!DOCTYPE rss [<!ENTITY test "private">]>' + valid,
                     b'<?xml version="1.0" encoding="ISO-8859-1"?>' + valid,
                     valid.decode().encode('utf-16'), b' ' * bridge.sources._LIMIT + valid):
            self.http.reset_mock()
            self.http.return_value = response(data)
            with self.assertRaises(bridge.sources.SourceError) as error:
                chapters.latest(SERIES)
            self.http.assert_called_once()
            self.assertNotIn('private', str(error.exception))
        self.http.reset_mock()
        self.http.return_value = response(valid, status=307)
        with self.assertRaises(bridge.sources.SourceError):
            chapters.latest(SERIES)
        self.http.assert_called_once()

    def test_owner_rechecks_clickable_urls_and_episode_identity_after_ipc(self):
        row = dict(number=1, title='Test', url=VIEWER + '1')
        with patch.object(client, '_call') as rpc:
            for bad in (None, {}, [], [None], [row, row], [dict(row, url='https://elsewhere.invalid/')],
                        [dict(row, number=True)], [dict(row, number=2)], [dict(row, tracking='private')],
                        [dict(row, title='a' * 141)], [row, dict(row, number=2, url=VIEWER + '2')]):
                rpc.return_value = bad
                with self.assertRaises(client.SourceError):
                    client.chapters(SERIES)
        self.http.assert_not_called()
