"""Exercise provider requests and parsing with a fake HTTP transport."""
from datetime import datetime, timezone
from http.client import BadStatusLine
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch
from urllib.request import AbstractHTTPHandler

FILE = Path(__file__).resolve().parents[1] / 'modules/anime/app/sources.py'
spec = importlib.util.spec_from_file_location('anime_sources', FILE)
sources = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sources)

NOW = int(datetime(2025, 12, 31, 12, tzinfo=timezone.utc).timestamp())
MEDIA = {'id': 35, 'type': 'ANIME', 'isAdult': False, 'popularity': 4021,
         'title': {'romaji': 'Neko', 'english': 'The Cat', 'native': '猫'},
         'synonyms': ['Neko', 'Cat', None, 4], 'description': 'One<br>\n cat &amp; friends.'}
AIRING = {'airingAt': NOW, 'episode': 3, 'media': MEDIA}
SUB = {'title': 'The Cat', 'english': 'The Cat', 'romaji': 'Neko', 'airType': 'sub',
       'episodeNumber': 3, 'episodeDate': '2025-12-31T13:00:00+01:00'}
RAW = dict(SUB, airType='raw')
RELEASE = {'info_hash': 'A1' * 20, 'title': '[Group] Neko - 03 [1080p].mkv', 'timestamp': NOW,
           'seeders': 0, 'total_size': 1024, 'torrent_url': 'https://invalid.example/test',
           'magnet_uri': 'magnet:?xt=untrusted', 'info_hash_v2': 'b' * 64}


def page(entries, more=False):
    return {'data': {'Page': {'pageInfo': {'hasNextPage': more}, 'airingSchedules': entries}}}


def response(payload, status=200):
    reply = MagicMock(code=status, status=status)
    reply.info.return_value = {'location': 'https://elsewhere.invalid/redirect'}
    reply.__enter__.return_value = reply
    reply.read.return_value = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return reply


class AnimeSourceTests(unittest.TestCase):
    def setUp(self):
        transport = patch.object(AbstractHTTPHandler, 'do_open')
        self.http = transport.start()
        self.addCleanup(transport.stop)
        delay = patch.object(sources.time, 'sleep')
        self.sleep = delay.start()
        self.addCleanup(delay.stop)

    def requests(self):
        requests = [call.args[1] for call in self.http.call_args_list]
        for request in requests:
            self.assertFalse(request.has_proxy())
            self.assertEqual(request.type, 'https')
            self.assertGreater(request.timeout, 0)
            self.assertLessEqual(request.timeout, 10)
        return requests

    def test_paged_window_filters_adult_unknown_and_malformed_rows(self):
        ignored = [dict(AIRING, media=dict(MEDIA, **change)) for change in (
            {'isAdult': True}, {'isAdult': None}, {'isAdult': 0}, {'type': 'MANGA'}, {'id': True},
            {'title': {'english': 'control\x00'}, 'synonyms': []})]
        ignored += [dict(AIRING, episode=True), dict(AIRING, airingAt=NOW + sources._WEEK + 1)]
        self.http.side_effect = [
            response(page([dict(AIRING, airingAt=NOW - 60), *ignored], more=True)),
            response(page([dict(AIRING, episode=4, airingAt=NOW + 60)])),
        ]
        shows = sources.catalog(NOW)
        self.assertEqual(shows[0], {'id': '35', 'title': 'The Cat', 'aliases': ['Neko', '猫', 'Cat'],
                                    'air_at': NOW - 60, 'episode': 3, 'popularity': 4021,
                                    'description': 'One cat & friends.'})
        self.assertEqual(shows[1:], [dict(shows[0], episode=4, air_at=NOW + 60)])
        self.sleep.assert_called_once_with(2)
        for number, request in enumerate(self.requests(), 1):
            self.assertEqual(request.full_url, 'https://graphql.anilist.co')
            self.assertEqual(request.get_method(), 'POST')
            self.assertFalse(request.has_header('Authorization'))
            body = json.loads(request.data)
            self.assertIn('airingSchedules(', body['query'])
            self.assertEqual(body['variables'], {'page': number, 'start': NOW - 604801, 'end': NOW + 604801})

    def test_bad_or_incomplete_catalog_never_replaces_cached_list(self):
        for bad in (None, {}, page([]), page([{}]), page([AIRING], more=1),
                    page([AIRING] * 51), dict(page([AIRING]), errors=[{'message': 'private'}])):
            self.http.return_value = response(bad)
            with self.assertRaises(sources.SourceError):
                sources.catalog(NOW)
        self.http.reset_mock()
        self.http.return_value = response(page([AIRING], more=True))
        with self.assertRaises(sources.SourceError):
            sources.catalog(NOW)
        self.assertEqual(self.http.call_count, sources._PAGES)

    def test_sub_weeks_cross_iso_year_and_raw_fallback_is_ignored(self):
        self.http.side_effect = [
            response([RAW]),
            response([dict(SUB, delayedUntil='0001-01-01T00:00:00Z', subtractedEpisodeNumber=None),
                      dict(SUB, airType='dub'),
                      dict(SUB, episodeNumber=0), dict(SUB, episodeNumber=900, subtractedEpisodeNumber=1)]),
            response([RAW]),
        ]
        self.assertEqual(sources.subs('dummy-token', NOW), [
            {'title': 'The Cat', 'aliases': ['Neko'], 'episode': 3, 'sub_at': NOW, 'delayed': False},
        ])
        requests = self.requests()
        self.assertEqual([r.full_url for r in requests], [
            f'https://animeschedule.net/api/v3/timetables/sub?year={year}&week={week}&tz=UTC'
            for year, week in [(2025, 52), (2026, 1), (2026, 2)]])
        for request in requests:
            self.assertEqual(request.get_header('Authorization'), 'Bearer dummy-token')
            self.assertEqual(request.get_method(), 'GET')

    def test_delays_and_bounded_multi_episode_estimates(self):
        self.http.side_effect = [response([RAW]), response([
            dict(SUB, airingStatus='delayed-air', delayedUntil='2026-01-01T12:00:00Z',
                 subtractedEpisodeNumber=2),
            dict(SUB, status='Delayed', episodeNumber=4),
        ]), response([RAW])]
        rows = sources.subs('dummy', NOW)
        self.assertEqual([(r['episode'], r['sub_at'], r['delayed']) for r in rows],
                         [(2, NOW + 86400, True), (3, NOW + 86400, True), (4, NOW, True)])

    def test_missing_or_malformed_week_rejects_the_entire_refresh(self):
        for bad in (None, [], [{}], [dict(SUB, episodeDate='2025-12-31T12:00:00')],
                    [dict(SUB, delayedUntil='broken')], [dict(SUB, episodeNumber=True)],
                    [dict(SUB, subtractedEpisodeNumber=4)]):
            self.http.side_effect = [response([SUB]), response(bad), response([RAW])]
            with self.assertRaises(sources.SourceError):
                sources.subs('dummy', NOW)
        self.http.side_effect = [response([RAW]) for _ in range(3)]
        self.assertEqual(sources.subs('dummy', NOW), [])

    def test_sub_token_and_redirect_do_not_leak(self):
        for invalid in (None, '', 'non ascii', 'a\nb', 'x' * 4097):
            with self.assertRaises(sources.SourceError):
                sources.subs(invalid, NOW)
        self.http.assert_not_called()
        self.http.return_value = response(b'', status=302)
        with self.assertRaises(sources.SourceError) as caught:
            sources.subs('private', NOW)
        self.assertNotIn('private', str(caught.exception))
        self.assertEqual(self.http.call_count, 1)
        self.http.return_value.close.assert_called_once()

    def test_releases_keep_conflicts_drop_links_and_reject_unusable_hashes(self):
        bad = [dict(RELEASE, info_hash=v) for v in (None, '0' * 64, 'x' * 40, 'a' * 40 + '\n', 1)]
        bad += [dict(RELEASE, title=t) for t in ('\u202eCat', 'x' * 513, '\ud800', 'magnet:?private')]
        self.http.return_value = response([
            *bad, RELEASE, dict(RELEASE, timestamp=True), dict(RELEASE, title='Conflict',
                                                               total_size=-2, seeders=True)])
        self.assertEqual(sources.releases(), [
            {'hash': 'a1' * 20, 'title': RELEASE['title'], 'published': NOW, 'size': 1024, 'seeders': 0},
            {'hash': 'a1' * 20, 'title': 'Conflict', 'published': NOW, 'seeders': None},
        ])
        request, = self.requests()
        self.assertEqual(request.full_url, 'https://feed.animetosho.org/json')
        self.assertFalse(request.has_header('Authorization'))
        self.http.return_value.read.assert_called_once_with(sources._LIMIT + 1)

    def test_provider_failures_are_bounded_and_redacted(self):
        oversized = json.dumps([RELEASE]).encode().ljust(sources._LIMIT + 1)
        for result in (TimeoutError('private'), BadStatusLine('private'), response([RELEASE], 429),
                       response(b'\xff'), response(b'private'), response(oversized),
                       response([]), response({}), response([None]), response([{}]), response([RELEASE] * 501)):
            self.http.reset_mock()
            self.http.side_effect = [result]
            with self.assertRaises(sources.SourceError) as caught:
                sources.releases()
            self.assertNotIn('private', str(caught.exception))
            self.assertEqual(self.http.call_count, 1)
