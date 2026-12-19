"""Only synthetic movie metadata and an intercepted HTTP transport."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.request import AbstractHTTPHandler

from test_anime_sources import response

APP = Path(__file__).resolve().parents[1] / 'modules/anime/app'
with patch.object(sys, 'path', [str(APP), *sys.path]):
    import film_feed


TORRENT = {'hash': 'D5' * 20, 'quality': '1080p', 'seeds': 7, 'size_bytes': 4_400_000_000,
           'date_uploaded_unix': 1_800_000_000, 'type': 'web', 'video_codec': 'x264',
           'url': 'https://example.invalid/private', 'magnet': 'magnet:?xt=ignored'}
MOVIE = {'title': 'River Crossing', 'year': 2023, 'imdb_code': 'tt12345678',
         'torrents': [TORRENT], 'description_full': 'private', 'date_uploaded_unix': 1}


def page(movies):
    return {'status': 'ok', 'status_message': 'private', 'data': {'movies': movies}}


class FilmFeedTests(unittest.TestCase):
    def setUp(self):
        transport = patch.object(AbstractHTTPHandler, 'do_open')
        self.http = transport.start()
        self.addCleanup(transport.stop)

    def test_fixed_request_and_only_reviewable_fields(self):
        self.http.return_value = response(page([MOVIE]))
        self.assertEqual(film_feed.latest(), [
            dict(title='River Crossing (2023) 1080p WEB x264', name='River Crossing',
                 year=2023, imdb='tt12345678', hash='d5' * 20, quality='1080p', published=1_800_000_000,
                 seeders=7, size=4_400_000_000)])
        with self.assertRaises(TypeError):
            film_feed.latest('untrusted')
        self.http.assert_called_once()
        request = self.http.call_args.args[1]
        self.assertEqual(request.full_url,
                         'https://movies-api.accel.li/api/v2/list_movies.json?limit=50&sort_by=date_added&order_by=desc')
        self.assertFalse(request.has_header('Authorization'))
        self.assertFalse(request.has_proxy())
        self.assertIsNone(request.data)
        self.assertEqual(request.get_method(), 'GET')
        self.assertLessEqual(request.timeout, 8)

    def test_conflicting_claims_preserved_and_untrusted_optional_fields_omitted(self):
        other = dict(TORRENT, quality='2160P', seeds=True, type='magnet:private', video_codec='unknown')
        self.http.return_value = response(page([
            MOVIE, dict(MOVIE, title='The Other Bank', imdb_code='tt12345679',
                        torrents=[other, dict(TORRENT, seeds=0)])]))
        rows = film_feed.latest()
        self.assertEqual([r['hash'] for r in rows], ['d5' * 20] * 3)
        self.assertEqual([r['seeders'] for r in rows], [7, None, 0])
        self.assertEqual(rows[1]['title'], 'The Other Bank (2023) 2160p')
        self.assertNotEqual(rows[0]['imdb'], rows[1]['imdb'])

    def test_bad_film_and_variant_fields_are_skipped(self):
        movies = [dict(MOVIE, **bad) for bad in (
            {'title': 'magnet:?xt=example'}, {'title': 'https://example.invalid'},
            {'title': 'ＭＡＧＮＥＴ：xxx'}, {'title': 'y\u202ez'}, {'title': 'a\u2028b'},
            {'title': '<a href="bad">'}, {'title': 'x' * 161}, {'title': 1},
            {'imdb_code': 'tt９９９９９９９'}, {'imdb_code': 'tt1234567x'}, {'imdb_code': []},
            {'year': 1869}, {'year': 2101}, {'year': '2023'}, {'adult': True})]
        for bad in ({'hash': 'a' * 64}, {'hash': 'z' * 40}, {'hash': []}, {'seeds': 1, 'size_bytes': 0},
                    {'quality': '1080p\n'}, {'quality': '3D'}, {'date_uploaded_unix': None},
                    {'date_uploaded_unix': True}, {'size_bytes': 2**53}, {'size_bytes': '30'}):
            movies.append(dict(MOVIE, torrents=[dict(TORRENT, **bad)]))
        self.http.return_value = response(page(movies + [MOVIE]))
        self.assertEqual(len(film_feed.latest()), 1)
        self.http.return_value = response(page(movies))
        with self.assertRaises(film_feed.sources.SourceError):
            film_feed.latest()

    def test_unusable_and_oversized_batches_fail_without_provider_messages_or_redirects(self):
        for payload in (None, [], {}, {'status': 'ok', 'data': None}, dict(page([MOVIE]), status='error'),
                        page([]), page([None]), page([MOVIE] * 51), page([dict(MOVIE, torrents=[TORRENT] * 11)]),
                        page([dict(MOVIE, torrents=[None])]), b'not-json', b'x' * (film_feed.sources._LIMIT + 1)):
            self.http.return_value = response(payload)
            with self.assertRaises(film_feed.sources.SourceError) as caught:
                film_feed.latest()
            self.assertNotIn('private', str(caught.exception))
        self.http.reset_mock()
        self.http.return_value = response(b'', status=307)
        with self.assertRaises(film_feed.sources.SourceError):
            film_feed.latest()
        self.http.assert_called_once()
