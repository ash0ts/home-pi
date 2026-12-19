"""Fictional release names and dummy hashes. Nothing contacts a swarm."""
import base64
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import quote

APP = Path(__file__).resolve().parents[1] / 'modules/anime/app'
with patch.object(sys, 'path', [str(APP), *sys.path]):
    from screen_match import identify, parse_magnet


DIGEST = 'ab' * 20
MAGNET = 'magnet:?xt=urn:btih:' + DIGEST
TITLE = 'Planet Line'
MOVIE = dict(title=TITLE, kind='movie', year=2024)
SHOW = dict(title=TITLE, kind='series', year=2021)
SHELF = {'film': MOVIE, 'show': SHOW}


class ScreenMagnetTests(unittest.TestCase):
    def test_only_normalized_fields_survive(self):
        name = 'Planet Line (2024) [1080p].mkv'
        extras = '&tr=https%3A%2F%2Ftracker.invalid%2Fprivate&tr=udp://else.invalid&ws=https://example.invalid'
        for digest in (DIGEST.upper(), base64.b32encode(bytes.fromhex(DIGEST)).decode().lower()):
            link = 'MAGNET:?DN=' + quote(name) + '&XT=URN%3ABTIH%3A' + digest + extras
            self.assertEqual(parse_magnet(link), {'title': name, 'hash': DIGEST, 'quality': '1080p'})
        self.assertEqual(parse_magnet(MAGNET + '&dn=Planet+Line+S01E04')['title'], 'Planet Line S01E04')

    def test_allow_name_only_if_display_name_absent(self):
        name = 'Planet.Line.S01E04'
        self.assertEqual(parse_magnet(MAGNET, name), {'title': name, 'hash': DIGEST, 'quality': ''})
        for suffix, supplied in (('', ''), ('&dn=', name), ('&dn=one', name), ('&dn=one&DN=two', ''),
                                 ('&dn=one&dn.1=two', ''), ('', None), ('', ' '), ('', 'x' * 241)):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                parse_magnet(MAGNET + suffix, supplied)

    def test_require_one_well_formed_v1_topic_and_bounded_input(self):
        for uri in (None, 0, {}, '', DIGEST, 'https://example.invalid', 'magnet:?tr=one',
                    'magnet:?xt=urn:btmh:' + DIGEST, MAGNET[:-1], MAGNET + '0',
                    'magnet:?xt=urn:btih:' + '0' * 32, MAGNET + '&xt=urn:btih:' + DIGEST,
                    MAGNET + '&XT.2=other', MAGNET + '&%78t=other', MAGNET + '#anything',
                    MAGNET + '\n&xl=1', MAGNET + '&tr=malformed%', MAGNET + '&tr=%ff',
                    MAGNET + '&tr=x' * 64, MAGNET + '&tr=' + 'x' * 6144):
            with self.subTest(uri=str(uri)[:48]), self.assertRaises(ValueError):
                parse_magnet(uri, 'Film 2020')

    def test_bad_text_never_reflected_or_reinterpreted(self):
        for extra in ('\n', '\u202e', '\u2066', '\u0000', '\u2028', '<script>', '..\\x',
                      'https://example.invalid', 'magnet:?xt=x', 'ｗｗｗ.example.invalid',
                      'http%3A%2F%2Fexample.invalid', ' ＆tr＝xyz'):
            title = 'private.title.2024.' + extra
            for link, name in ((MAGNET + '&dn=' + quote(title), ''), (MAGNET, title)):
                with self.subTest(extra=extra), self.assertRaises(ValueError) as raised:
                    parse_magnet(link, name)
                self.assertNotIn('private', str(raised.exception))
        for uri in (MAGNET + '&dn=%ED%A0%80', MAGNET + '&dn=\ud800'):
            with self.assertRaises(ValueError):
                parse_magnet(uri)

    def test_quality_claims_cannot_conflict(self):
        self.assertEqual(parse_magnet(MAGNET, 'Film.2024.2160p.4K.mkv')['quality'], '2160p')
        with self.assertRaises(ValueError):
            parse_magnet(MAGNET, 'Film.2024.4K.1080p')


class ScreenMatchingTests(unittest.TestCase):
    def test_same_title_movie_requires_matching_year(self):
        shelf = dict(SHELF, early=dict(MOVIE, year=1990))
        for title in ('Planet.Line.2024.1080p.mkv', 'Planet Line (2024)', 'PLANET_LINE_2024 [4K]'):
            self.assertEqual(identify(title, shelf), {'id': 'film', 'season': 0, 'episode': 0})
        self.assertEqual(identify('Planet-Line (1990) Blu-ray x264 AAC5.1.mp4', shelf)['id'], 'early')
        for name in ('Planet Line', 'Planet.Line.1080p', 'Planet.Line.2021', 'Planet.Line.2.2024',
                     'Planet.Line.2024.S01E01', 'Planet.2024', 'Planet.Line.2024.2025'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                identify(name, shelf)

    def test_single_episode_with_optional_premiere_year(self):
        for name in ('Planet.Line.S02E03.720p', 'planet line s2e3', 'Planet Line 2021 S02E003.mkv',
                     'Planet.Line.(2021).S02E03.1080p.WEB-DL.DDP5.1.H.264.mp4'):
            self.assertEqual(identify(name, SHELF), {'id': 'show', 'season': 2, 'episode': 3})
        self.assertEqual(identify('軌道線 Ｓ０１Ｅ２３', {'a': dict(SHOW, title='軌道線')})['episode'], 23)
        with self.assertRaises(ValueError):
            identify('Planet.Line.2025.S02E03', SHELF)

    def test_ambiguous_remake_and_normalized_collisions(self):
        shelf = dict(SHELF, remake=dict(SHOW, title='PLANET-LINE', year=2023))
        with self.assertRaisesRegex(ValueError, 'Several'):
            identify('Planet.Line.S01E01', shelf)
        self.assertEqual(identify('Planet.Line.2023.S01E01', shelf)['id'], 'remake')
        with self.assertRaisesRegex(ValueError, 'Several'):
            identify('Planet.Line.2024', dict(SHELF, other=dict(MOVIE, title='Planet_Line')))
        with self.assertRaises(ValueError):
            identify('Planet.Line.2024', {})

    def test_no_packs_ranges_specials_or_alternate_files(self):
        for end in ('S01', 'S01E00', 'S00E01', 'S01E01-03', 'S01E01 + E02', 'S01E01E02',
                    'S01E01.S02E02', 'S01E01.5', 'S01E01.Sample', 'S01E01 [Special]', 'S01E01.7z',
                    '2024.Collection', '2024.1080p.720p', '2024.mkv.exe', '2024.srt',
                    '2024.1080p.zip', '2024.Trailer', '2024.Part.1', '2024.Extras', '2024.1080p.Pack'):
            with self.subTest(end=end), self.assertRaises(ValueError):
                identify('Planet.Line.' + end, SHELF)
