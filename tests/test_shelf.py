"""Private watchlist and queue contract with disposable state and fixed fake feeds."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
from pathlib import Path
import stat
import tempfile
from threading import Event
import unittest
from unittest.mock import call, patch

from test_anime_library import library, NOW, SHOW, FILE, SEND

FILM = dict(title='River Test', kind='movie', year=2024)
TV = dict(title='River Test', kind='series', year=2018)
MOVIE = dict(FILM, id='tt12345678', description='A short film.', genres=['Drama'])
SERIES = dict(TV, id='tt98765432', description='A miniature series.', genres=['Mystery'])
FILM_NAME = 'River.Test.2024.1080p.mkv'
TV_NAME = 'River.Test.S02E04.720p.mp4'


def magnet(name, digit='1'):
    return f"magnet:?xt=urn:btih:{digit * 40}&dn={name}&tr=https%3A%2F%2Ftracker.invalid%2Fprivate"


def approval(row):
    return dict(action='queue_screen', **{k: row[k] for k in ('id', 'season', 'episode', 'hash')})


class ShelfFixture(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.path = Path(stack.enter_context(tempfile.TemporaryDirectory())) / 'owner.json'
        self.now = stack.enter_context(patch.object(library, 'time')).time
        self.now.return_value = NOW
        self.app = library.Library(self.path)
        self.vpn = stack.enter_context(patch.object(library, 'vpn_ready', return_value=True))
        self.screen = stack.enter_context(patch.object(library.bridge, 'screen',
                                            side_effect=lambda name: [MOVIE if name == 'movie' else SERIES]))
        self.catalog = stack.enter_context(patch.object(library.bridge, 'catalog', return_value=[SHOW]))
        stack.enter_context(patch.object(library.bridge, 'releases', return_value=[FILE]))
        self.add = stack.enter_context(patch.object(library.bridge, 'add'))
        self.listed = stack.enter_context(patch.object(library.bridge, 'listed', return_value=True))
        self.app.poll()

    def save(self, item):
        self.app.change(dict(action='save_title', **item))

    def imported(self, name, digit='1'):
        self.app.change(dict(action='import', magnets=magnet(name, digit)))
        return approval(self.app.snapshot()['imports'][-1])


class ShelfTests(ShelfFixture):
    def test_chart_opt_in_retains_no_search_or_title_data_in_polls(self):
        self.screen.assert_not_called()
        self.assertFalse(self.path.exists())
        self.app.change(dict(action='charts', enabled=True))
        self.app.poll()
        self.assertEqual(self.screen.call_args_list, [call('movie'), call('series')])
        state = self.app.snapshot()
        item = state['charts']['movie'][0]
        self.assertNotIn('description', item)
        self.assertEqual(self.app.summary(item['id']), {'description': MOVIE['description']})
        self.assertNotIn('charts', self.app.status())
        self.assertNotIn(MOVIE['title'], self.path.read_text())
        save = dict(action='save_title', kind='movie', catalog=item['id'], key=item['key'])
        with self.assertRaises(library.Problem):
            self.app.change(dict(save, key='stale'))
        self.app.change(dict(save, title='Forged'))
        self.assertEqual(self.app.snapshot()['shelf'][item['key']], dict(FILM, imdb=MOVIE['id']))
        self.app.poll()
        self.assertEqual(self.screen.call_count, 2)
        self.screen.side_effect = library.bridge.SourceError()
        self.now.return_value += 21600
        self.app.poll()
        self.assertEqual(self.app.snapshot()['charts'], state['charts'])
        self.assertTrue(self.app.status()['sources']['movie']['failed'])
        self.assertFalse(self.app.snapshot()['pause'])
        self.app.change(dict(action='charts', enabled=False))
        self.assertIsNone(self.app.summary(item['id']))
        again = library.Library(self.path)
        again.poll()
        self.assertEqual(self.screen.call_count, 4)
        self.assertEqual(again.snapshot()['shelf'][item['key']], dict(FILM, imdb=MOVIE['id']))
        self.add.assert_not_called()

    def test_ambiguous_chart_rows_never_replace_a_known_good_list(self):
        self.app.change(dict(action='charts', enabled=True))
        self.app.poll()
        first = self.app.snapshot()['charts']['movie']
        self.now.return_value += 21600
        self.screen.side_effect = lambda kind: ([MOVIE, dict(MOVIE, id='tt22345678', title='River.Test')]
                                               if kind == 'movie' else [SERIES])
        self.app.poll()
        self.assertEqual(self.app.snapshot()['charts']['movie'], first)
        self.assertTrue(self.app.snapshot()['sources']['movie']['failed'])
        self.assertFalse(self.app.snapshot()['sources']['series']['failed'])

    def test_turn_off_during_read_drops_inflight_chart_and_skips_next(self):
        started, resume = Event(), Event()

        def wait(kind):
            started.set()
            resume.wait(2)
            return [MOVIE]
        self.screen.side_effect = wait
        self.app.change(dict(action='charts', enabled=True))
        with ThreadPoolExecutor(1) as executor:
            job = executor.submit(self.app.poll)
            self.assertTrue(started.wait(1))
            self.app.change(dict(action='charts', enabled=False))
            resume.set()
            job.result(2)
        self.screen.assert_called_once_with('movie')
        self.assertFalse(self.app.snapshot()['charts']['movie'])
        self.assertFalse(self.app.snapshot()['sources']['movie']['active'])

    def test_movie_tv_batch_review_only_then_separate_seasons_and_movie_history(self):
        self.save(FILM)
        self.save(TV)
        links = [magnet(FILM_NAME), magnet(TV_NAME, '2'), magnet(TV_NAME.replace('S02', 'S01'), '3')]
        self.app.change(dict(action='import', magnets='\n'.join(links)))
        self.add.assert_not_called()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertNotIn('magnet:', self.path.read_text())
        self.assertNotIn('tracker.invalid', json.dumps(self.app.snapshot()))
        first, second, third = [approval(row) for row in self.app.snapshot()['imports']]
        self.app.change(dict(first, category='tv'))
        self.app.change(dict(second, category='movie'))
        self.app.change(third)
        self.assertEqual(self.add.call_args_list, [call('1' * 40, category='movie'), call('2' * 40), call('3' * 40)])
        self.assertFalse(self.app.snapshot()['imports'])
        self.app.change(dict(action='progress', hash=first['hash'], minutes=50, watched=True))
        again = library.Library(self.path)
        history = again.snapshot()['history']
        self.assertEqual([(r['kind'], r['season'], r['episode']) for r in history],
                         [('series', 1, 4), ('series', 2, 4), ('movie', 0, 0)])
        self.assertTrue(history[-1]['watched'])
        self.assertEqual(history[-1]['minutes'], 50)
        with self.assertRaises(library.Problem):
            self.imported(TV_NAME, '4')

    def test_invalid_imports_are_atomic_and_never_echo_private_input(self):
        self.save(FILM)
        self.save(TV)
        before = self.path.read_bytes()
        for bad in (None, {}, '', 'a' * 6145, magnet(FILM_NAME) + '\n' + magnet('secret', '4'),
                    magnet(FILM_NAME) + '\n' + magnet(TV_NAME), magnet('secret'),
                    '\n'.join([magnet(FILM_NAME)] * 26)):
            with self.assertRaises(library.Problem) as err:
                self.app.change(dict(action='import', magnets=bad))
            self.assertNotIn('secret', str(err.exception))
            self.assertEqual(before, self.path.read_bytes())
        with self.assertRaises(library.Problem):
            self.app.change(dict(action='import', magnets=magnet(FILM_NAME), id='wrong'))
        for item in (dict(FILM, year=True), dict(FILM, kind='url'), dict(FILM, title=[]),
                     dict(FILM, title='  '), dict(FILM, title='RIVER_TEST'), dict(FILM, title='...'),
                     dict(FILM, title=magnet('secret')), dict(FILM, title='https://example.invalid/private')):
            with self.assertRaises(library.Problem):
                self.save(item)
        self.add.assert_not_called()

    def test_remake_cannot_silently_reassign_or_send_a_stale_approval(self):
        self.save(TV)
        request = self.imported(TV_NAME)
        for bogus in (dict(request, season=3), dict(request, episode=True), dict(request, hash='b' * 40),
                      dict(request, id='incorrect')):
            with self.assertRaises(library.Problem):
                self.app.change(bogus)
        self.save(dict(TV, year=2025))
        self.assertTrue(self.app.snapshot()['imports'][0]['ambiguous'])
        with self.assertRaises(library.Problem):
            self.app.change(request)
        self.app.change(dict(action='remove_title', id=request['id']))
        with self.assertRaises(library.Problem):
            self.app.change(request)
        self.assertFalse(self.app.snapshot()['imports'])
        self.add.assert_not_called()

    def test_reviewed_incompatible_versions_share_a_slot_and_discard_revokes(self):
        self.save(FILM)
        first = self.imported(FILM_NAME)
        self.app.change(dict(action='discard', hash=first['hash']))
        with self.assertRaises(library.Problem):
            self.app.change(first)
        self.imported(FILM_NAME)
        other = self.imported(FILM_NAME.replace('1080p', '720p'), '3')
        self.app.change(other)
        self.assertFalse(self.app.snapshot()['imports'])
        with self.assertRaises(library.Problem):
            self.app.change(first)
        self.add.assert_called_once_with(other['hash'], category='movie')

    def test_no_send_on_vpn_failure_stalled_worker_or_failed_disk_write(self):
        self.save(TV)
        request = self.imported(TV_NAME)
        self.vpn.return_value = False
        with self.assertRaises(library.Problem):
            self.app.change(request)
        self.vpn.return_value = True
        self.app.poll()
        self.now.return_value += 241
        with self.assertRaises(library.Problem):
            self.app.change(request)
        self.app.poll()
        with patch.object(library, '_commit', side_effect=OSError), self.assertRaises(OSError):
            self.app.change(request)
        self.assertIsNone(self.app.snapshot()['pending'])
        self.add.assert_not_called()

    def test_unconfirmed_movie_blocks_anime_reconciles_without_replay(self):
        self.app.change(dict(action='follow', id=SHOW['id']))
        self.app.poll()
        self.save(FILM)
        request = self.imported(FILM_NAME)
        self.add.side_effect = library.bridge.QueueError()
        with self.assertRaises(library.Problem):
            self.app.change(request)
        again = library.Library(self.path)
        again.poll()
        decision = again.snapshot()['pending']
        self.assertEqual(decision['kind'], 'movie')
        for item in (request, SEND):
            with self.assertRaises(library.Problem):
                again.change(item)
        again.change(dict(action='check', decision=decision['decision'], hash=decision['hash']))
        self.assertFalse(again.snapshot()['imports'])
        self.assertEqual(again.snapshot()['history'][0]['kind'], 'movie')
        self.assertTrue(again.snapshot()['matches'][0]['eligible'])
        self.add.assert_called_once_with(request['hash'], category='movie')
        self.listed.assert_called_once_with(request['hash'])

    def test_unrelated_provider_outage_does_not_prevent_local_matching(self):
        self.catalog.side_effect = library.bridge.SourceError()
        self.now.return_value += 3600
        self.app.poll()
        self.assertTrue(self.app.snapshot()['pause'])
        self.save(FILM)
        self.app.change(self.imported(FILM_NAME))
        self.add.assert_called_once_with('1' * 40, category='movie')
