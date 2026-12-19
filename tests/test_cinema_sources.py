"""The optional movie and TV catalogs use synthetic metadata and fake HTTP."""
from datetime import datetime, timezone
import unittest
from unittest.mock import patch
from urllib.request import AbstractHTTPHandler

from test_anime_sources import response, sources


MOVIE = {'type': 'movie', 'id': 'tt900000001', 'name': 'A Quiet Reel', 'releaseInfo': '2025',
         'description': 'First<br>second &amp; third', 'genres': ['Drama', 'Drama', 'Fantasy'],
         'poster': 'https://elsewhere.invalid/image', 'trailerStreams': [{'url': 'ignored'}]}
SERIES = dict(MOVIE, type='series', id='tt900000002', releaseInfo='2014–', name='The Last Station')
NOW = int(datetime(2025, 1, 3, tzinfo=timezone.utc).timestamp())


def video(episode, day):
    return {'season': 2, 'episode': episode, 'name': 'Journey ' + str(episode),
            'released': f'2025-01-{day:02}T00:00:00.000Z', 'thumbnail': 'https://invalid.example'}


class CinemaSourceTests(unittest.TestCase):
    def setUp(self):
        transport = patch.object(AbstractHTTPHandler, 'do_open')
        self.http = transport.start()
        self.addCleanup(transport.stop)
        clock = patch.object(sources.time, 'time', return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def test_fixed_catalog_reads_return_only_safe_display_fields(self):
        self.http.return_value = response({'metas': [MOVIE, SERIES, MOVIE]})
        self.assertEqual(sources.screen('movie'), [
            {'id': MOVIE['id'], 'kind': 'movie', 'title': MOVIE['name'], 'year': 2025,
             'description': 'First second & third', 'genres': ['Drama', 'Fantasy']}])
        self.assertEqual(sources.screen('series'), [
            {'id': SERIES['id'], 'kind': 'series', 'title': SERIES['name'], 'year': 2014,
             'description': 'First second & third', 'genres': ['Drama', 'Fantasy']}])
        self.assertEqual(self.http.call_count, 2)
        for call, kind in zip(self.http.call_args_list, ('movie', 'series')):
            request = call.args[1]
            self.assertEqual(request.full_url,
                             f'https://cinemeta-catalogs.strem.io/top/catalog/{kind}/top.json')
            self.assertFalse(request.has_header('Authorization'))
            self.assertFalse(request.has_proxy())
            self.assertEqual(request.get_method(), 'GET')
            self.assertIsNone(request.data)
            self.assertLessEqual(request.timeout, 10)

    def test_invalid_categories_cannot_choose_a_request_destination(self):
        for kind in ('', 'series/other', 'movie?search=anything', 'https://elsewhere.invalid', [], None):
            with self.assertRaises(sources.SourceError):
                sources.screen(kind)
        self.http.assert_not_called()

    def test_bounds_dropped_links_and_bad_identity_or_year(self):
        bad = [dict(MOVIE, **change) for change in (
            {'id': 'tt１２３４５６７'}, {'id': []}, {'id': 'tt900000001x'},
            {'name': 'x' * 161}, {'name': 'magnet:?link'}, {'name': 'a\u202eb'},
            {'releaseInfo': True}, {'releaseInfo': '1869'}, {'releaseInfo': 2101},
            {'releaseInfo': '2000-2008'}, {'releaseInfo': '2000 words'},
            {'adult': True}, {'genres': ['Adult']})]
        for row in bad:
            self.http.return_value = response({'metas': [row]})
            with self.assertRaises(sources.SourceError):
                sources.screen('movie')
        self.http.return_value = response({'metas': [
            dict(MOVIE, genres=[1, 'b', 'c', 'd', 'e', 'f'], description='x' * 4096),
            dict(MOVIE, id='tt900000003', genres={}, description='https://elsewhere.invalid')
        ]})
        first, second = sources.screen('movie')
        self.assertEqual(first['genres'], list('bcde'))
        self.assertLessEqual(len(first['description']), 500)
        self.assertEqual(second['genres'], [])
        self.assertEqual(second['description'], '')

    def test_abbreviated_episode_lists_give_nearest_aired_and_upcoming_only(self):
        videos = [video(5, 5), video(3, 3), video(1, 1), video(2, 3), video(4, 4)]
        self.http.return_value = response({'metas': [dict(SERIES, videos=videos, releaseInfo='2014–2025')]})
        show, = sources.screen('series')
        self.assertEqual(show['episodes'], [
            {'season': 2, 'episode': 3, 'title': 'Journey 3', 'air_at': NOW},
            {'season': 2, 'episode': 4, 'title': 'Journey 4', 'air_at': NOW + 86400}])
        self.assertEqual(len(show['schedule']), 5)
        self.assertIn([2, 5, NOW + 2 * 86400], show['schedule'])
        for batch, expected in (([video(2, 2), video(1, 1)], 2), ([video(5, 5), video(4, 4)], 4)):
            self.http.return_value = response({'metas': [dict(SERIES, videos=batch)]})
            hint, = sources.screen('series')[0]['episodes']
            self.assertEqual(hint['episode'], expected)

    def test_ambiguous_or_malformed_episode_hints_leave_catalog_usable(self):
        bad = [dict(video(3, 3), **change) for change in (
            {'season': 0}, {'episode': True}, {'season': 1.5}, {'episode': -1},
            {'released': '2025-01-03T00:00:00'}, {'released': None}, {'released': 'invalid'})]
        for videos in ([], None, {}, [video(1, 1)] * 101, [*bad, None, video(1, 1), video(1, 2)]):
            self.http.return_value = response({'metas': [dict(SERIES, videos=videos)]})
            self.assertNotIn('episodes', sources.screen('series')[0])

    def test_conflicting_dates_survive_duplicates_but_conflicting_names_keep_the_date(self):
        videos = [video(1, 2), video(1, 5), video(1, 2), video(2, 4), dict(video(2, 4), name='Other')]
        self.http.return_value = response({'metas': [dict(SERIES, videos=videos)]})
        show, = sources.screen('series')
        self.assertEqual(show['schedule'], [[2, 1, None], [2, 2, NOW + 86400]])
        self.assertEqual(show['episodes'], [dict(season=2, episode=2, air_at=NOW + 86400, title='')])

    def test_unusable_catalog_does_not_replace_previous_results(self):
        for payload in (None, [], {}, {'metas': []}, {'metas': [MOVIE, None]},
                        {'metas': [MOVIE] * 101}, {'error': 'private', 'metas': [MOVIE]},
                        b'x' * (sources._LIMIT + 1)):
            self.http.return_value = response(payload)
            with self.assertRaises(sources.SourceError) as caught:
                sources.screen('movie')
            self.assertNotIn('private', str(caught.exception))
        self.http.reset_mock()
        self.http.return_value = response(b'', status=307)
        with self.assertRaises(sources.SourceError):
            sources.screen('series')
        self.http.assert_called_once()
