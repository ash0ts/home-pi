"""Offline catalog and torrent-name fixtures. No traffic, files or real hashes."""
import importlib.util
import json
from pathlib import Path
import unittest


APP = Path(__file__).resolve().parents[1] / 'modules/anime/app'
spec = importlib.util.spec_from_file_location('anime_matching', APP / 'matching.py')
matching = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matching)

SHOW = dict(id='41', title='Orbit Line', aliases=['軌道線', 'Orbital Path'], episode=7, air_at=1000)
FOLLOW = {'41': {'alias': '', 'offset': 0, 'group': ''}}


def release(title, index=1, **overrides):
    return {'title': title, 'hash': f'{index:040x}', 'published': 1200, 'seeders': 7, **overrides}


def find(*titles, shows=(SHOW,), follows=FOLLOW):
    return matching.matches(shows, [release(t, i) for i, t in enumerate(titles, 1)], follows)


class AnimeMatchingTests(unittest.TestCase):
    def test_realistic_labels_are_claims_only(self):
        title = '[SubsPlease] Orbit Line - 07 (1080p) [C0FFEE42].mkv'
        item = release(title, size=123456, seeders=None, link='do not forward extras')
        rows = matching.matches([SHOW], [item], FOLLOW)
        self.assertEqual(json.loads(json.dumps(rows)), [
            dict(id='41', episode=7, title=title, group='SubsPlease', quality='1080p',
                 subtitles='Unconfirmed', revision=1, hash=item['hash'], seeders=None,
                 published=1200, size=123456, eligible=True, reason='')])

    def test_exact_followed_names_including_unicode_and_season_numbers(self):
        second = dict(SHOW, title='Orbit Line 2nd Season', aliases=['軌道線 2'])
        self.assertEqual(find('Orbit Line - 07', follows={}), [])
        self.assertEqual(find('Orbit Line - 07', 'Orbit Line S01E07', 'Orbit Line S02E08',
                              'Orbit Line Season 2 Part 2 - 07', shows=[second]), [])
        rows = find('Orbit.Line.S02E07 [1080p]', 'orbit_line_season_2 - 007',
                    '軌道線 ２ – ０７ [720p]', shows=[second])
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row['eligible'] and row['episode'] == 7 for row in rows))
        self.assertEqual(find('Orbital-Path Episode 7')[0]['id'], SHOW['id'])

    def test_split_cour_requires_explicit_mapping_and_never_guesses(self):
        second = dict(SHOW, title='Orbit Line Part 2', aliases=[])
        names = ('Orbit Line - 19 [1080p] [JA + EN].mkv', 'Orbit Line - 07',
                 'Orbit Line Part 2 - 07', 'Orbit Line Part 2 - 19')
        self.assertEqual([r['title'] for r in find(*names, shows=[second])], [names[2]])
        rows = find(*names, shows=[second], follows={'41': {'offset': 12, 'alias': 'Orbit Line'}})
        self.assertEqual([r['title'] for r in rows], [names[0], names[2]])
        self.assertTrue(all(r['eligible'] and r['episode'] == 7 for r in rows))
        rows = find(*names, shows=[second], follows={'41': {'offset': 12}})
        self.assertEqual([r['title'] for r in rows], [names[3]])
        # The owner's input is data, never a regular expression.
        self.assertEqual(find('Other Show - 07', follows={'41': {'alias': '.*'}}), [])

    def test_alias_collision_is_held_even_for_an_unfollowed_different_episode(self):
        other = dict(SHOW, id='12', episode=1, title='Another Story', aliases=['Orbital-Path'])
        rows = find('Orbital Path - 07', 'Orbit Line - 07', shows=[other, SHOW, dict(SHOW, episode=8)])
        self.assertEqual([r['eligible'] for r in rows], [True, False])
        self.assertIn('shared', rows[1]['reason'])
        manual = find('Another Story - 07', shows=[SHOW, other], follows={'41': {'alias': 'Another Story'}})
        self.assertFalse(manual[0]['eligible'])
        self.assertEqual(find('Orbital Path - 07', shows=[SHOW, dict(other, episode=7)],
                              follows={'41': {}, '12': {}}), [])

    def test_batches_specials_conflicting_tags_and_wrong_files_never_qualify(self):
        for example in ('07-12', '01 ~ 07', '07.5', '07 [01-12]', '07 (Batch)', '07 [Special]',
                        'OVA 07', '07 [NCOP]', '07 [S02E09]', '07 [720p + 1080p]', '07.mkv.exe',
                        '07.zip', '07.srt', '07 [Signs & Songs]', '07 [English Dub]', '07 [RAW]',
                        '07 [No Subs]', '07 [No English Subs]', '07 [Dub Only] [JPN] [English Subs]',
                        '07 [English audio only]', '07 [08]', '07 [E08v2]', '07 [01 to 12]', '07 [S&S]',
                        '07' + '\u202e' + '[1080p]', '07 [1080p]' + '[' * 512):
            with self.subTest(example=example):
                rows = find('Orbit Line - ' + example)
                self.assertFalse(any(row['eligible'] for row in rows))
        self.assertFalse(find('[Batch] Orbit Line - 07')[0]['eligible'])

    def test_multiple_tracks_are_still_unverified(self):
        unknown = find('[Group] Orbit Line - 07 [Japanese + English Dual Audio]')[0]
        self.assertEqual(unknown['subtitles'], 'Unconfirmed')
        advertised = find('[Group] Orbit Line - 07 [Japanese Audio] [English Dub] [Full English Subs]')[0]
        self.assertTrue(advertised['eligible'])
        self.assertEqual(advertised['subtitles'], 'Japanese + English listed')

    def test_preference_language_quality_revision_and_swarm_before_feed_order(self):
        releases = [
            release('[Group] Orbit Line - 07 [2160p] [JA + EN]', 1, seeders=800),
            release('[Group] Orbit Line - 07 [1080p] [JA + EN]', 2),
            release('[Group] Orbit Line - 07v2 [1080p] [JA + EN]', 3, seeders=2),
            release('[Group] Orbit Line - 07v2 [1920x1080] [JPN Audio] [English Subs]', 4),
            release('[Group] Orbit Line - 07 [1080p] [Eng Sub]', 5),
            release('[Choice] Orbit Line - 07 [720p]', 6),
            release('[Choice] Orbit Line - 07 [1080p] [Signs only]', 7),
        ]
        pref = {'41': {'group': 'cHoIcE'}}
        rows = matching.matches([SHOW], releases, pref)
        self.assertEqual(rows, matching.matches([SHOW], reversed(releases), pref))
        self.assertEqual([int(r['hash'], 16) for r in rows], [6, 4, 3, 2, 1, 5, 7])
        self.assertEqual(rows[1]['revision'], 2)
        self.assertEqual(rows[1]['subtitles'], 'Japanese + English listed')
        self.assertFalse(rows[-1]['eligible'])

    def test_duplicate_hashes_use_conservative_values_without_mutating_inputs(self):
        first = release('Orbit Line - 07')
        feed = [first, dict(first, published=1100, seeders=0, size=42)]
        rows = matching.matches([SHOW], feed, FOLLOW)
        self.assertEqual(rows, matching.matches([SHOW], reversed(feed), FOLLOW))
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['published'], rows[0]['seeders'], rows[0]['size']), (1100, 0, 42))
        self.assertFalse(rows[0]['eligible'])
        self.assertEqual(first, release('Orbit Line - 07'))
        for conflict in [dict(first, title='Something else - 09'), dict(first, size=43)]:
            self.assertEqual(matching.matches([SHOW], feed + [conflict], FOLLOW), [])

    def test_delays_and_invalid_hashes_block_queueing(self):
        item = release('Orbit Line - 07')
        self.assertFalse(matching.matches([dict(SHOW, delayed=True)], [item], FOLLOW)[0]['eligible'])
        self.assertFalse(matching.matches([dict(SHOW, unresolved=True)], [item], FOLLOW)[0]['eligible'])
        self.assertEqual(matching.matches([SHOW], [dict(item, hash=item['hash'] + '&tr=x')], FOLLOW), [])

    def test_last_seen_follows_hash_even_if_size_drops_out(self):
        old = release('Orbit Line - 07', last_seen=1200, size=45000)
        fresh = release('Orbit Line - 07', last_seen=1800, seeders=None)
        for rows in ([old, fresh], [fresh, old]):
            candidate = matching.matches([SHOW], rows, FOLLOW)[0]
            self.assertEqual(candidate['last_seen'], 1800)
            self.assertIsNone(candidate['seeders'])
