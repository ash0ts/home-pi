"""Release checks never touch the owner's Pi, providers or media queue."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from threading import Event
from unittest.mock import call, patch

from test_anime_sources import sources
from test_shelf import FILM, TV, MOVIE, SERIES, NOW, SEND, SHOW, FILM_NAME, TV_NAME, ShelfFixture, approval, library


FILM_ROW = dict(name=FILM['title'], title='River Test (2024) 1080p WEB x264', year=2024,
                imdb=MOVIE['id'], quality='1080p', published=NOW - 2000, seeders=12, size=1000000000, hash='1' * 40)
EPISODE = dict(name=TV['title'], title='River Test S02E04 720p WEB h264 Group', year=None,
               season=2, episode=4, quality='720p', published=NOW - 1000, seeders=None, size=None, hash='2' * 40)


def send(row):
    return dict(approval(row), action='queue_auto')


class SuggestionTests(ShelfFixture):
    def setUp(self):
        super().setUp()
        self.batches = {'films': [FILM_ROW], 'episodes': [EPISODE]}
        self.read = self.enterContext(patch.object(library.bridge, 'latest', side_effect=self.batches.get))

    def enable(self, *items):
        for item in items:
            self.save(item)
        self.app.change(dict(action='auto_releases', enabled=True))
        self.app.poll()

    def rows(self):
        return self.app.snapshot()['suggestions']

    def advance(self, seconds=600):
        self.now.return_value += seconds
        self.app.poll()

    def test_checks_start_only_after_opt_in_and_first_title_of_each_kind(self):
        self.save(FILM)
        self.app.poll()
        self.assertFalse(self.app.snapshot()['auto_releases'])
        self.read.assert_not_called()
        self.app.change(dict(action='charts', enabled=True))
        self.app.poll()
        self.read.assert_not_called()
        with self.assertRaises(library.Problem):
            self.app.change(dict(action='auto_releases', enabled=1))
        self.enable()
        self.read.assert_called_once_with('films')
        self.save(TV)
        self.app.poll()
        self.advance(599)
        self.assertEqual(self.read.call_args_list, [call('films'), call('episodes')])
        self.advance(1)
        self.advance(1200)
        self.assertEqual(self.read.call_args_list[2:], [call('films'), call('films'), call('episodes')])
        self.assertNotIn(FILM_ROW['hash'], self.path.read_text())
        self.assertNotIn(TV['title'], json.dumps(self.app.status()))
        again = library.Library(self.path)
        self.assertTrue(again.snapshot()['auto_releases'])
        self.assertFalse(again.snapshot()['suggestions'])
        again.poll()
        self.assertEqual(len(again.snapshot()['suggestions']), 2)
        self.add.assert_not_called()

    def test_manual_and_automatic_digests_cannot_approve_each_other(self):
        self.enable(FILM)
        movie, = self.rows()
        with self.assertRaises(library.Problem):
            self.app.change(approval(movie))
        manual = self.imported(FILM_NAME)
        self.assertFalse(self.rows())
        with self.assertRaises(library.Problem):
            self.app.change(send(movie))
        self.app.change(dict(action='auto_releases', enabled=False))
        self.app.change(manual)
        self.add.assert_called_once_with(FILM_ROW['hash'], category='movie')

    def test_exact_year_titles_and_seasons_queue_only_the_selected_hash(self):
        self.batches['films'] += [dict(FILM_ROW, hash='3' * 40, seeders=99, title='Smaller release', quality='720p'),
                                  dict(FILM_ROW, hash='4' * 40, name='River Test II'),
                                  dict(FILM_ROW, hash='5' * 40, year=1994)]
        self.batches['episodes'].append(dict(EPISODE, season=1, hash='6' * 40))
        self.enable(FILM, TV)
        movie, other, second, first = self.rows()
        self.assertEqual([r['hash'][0] for r in self.rows()], ['1', '3', '2', '6'])
        self.assertIsNone(second['seeders'])
        for payload in [dict(send(movie), hash='0' * 40), dict(send(first), season=2),
                        dict(send(second), episode=True), dict(send(movie), id=second['id'])]:
            with self.assertRaises(library.Problem):
                self.app.change(payload)
        self.add.assert_not_called()
        self.app.change(dict(send(other), category='tv'))
        with self.assertRaises(library.Problem):
            self.app.change(send(movie))
        self.app.change(send(first))
        self.assertEqual(self.rows(), [second])
        self.app.change(send(second))
        self.assertFalse(self.rows())
        self.assertEqual(self.add.call_args_list, [call('3' * 40, category='movie'), call('6' * 40), call('2' * 40)])
        self.assertEqual([entry['source'] for entry in self.app.snapshot()['history']], ['episodes', 'episodes', 'films'])

    def test_catalog_identity_bound_to_saved_film_after_chart_is_turned_off(self):
        self.app.change(dict(action='charts', enabled=True))
        self.app.poll()
        item = self.app.snapshot()['charts']['movie'][0]
        self.app.change(dict(action='save_title', kind='movie', key=item['key'], catalog=item['id']))
        self.app.change(dict(action='charts', enabled=False))
        self.batches['films'] = [dict(FILM_ROW, imdb='tt9999999')]
        self.enable()
        self.assertFalse(self.rows())

    def test_ambiguous_series_and_conflicting_hashes_across_refreshes(self):
        self.enable(FILM, TV)
        movie, tv = self.rows()
        self.save(dict(TV, year=1999))
        self.batches['films'] = [dict(FILM_ROW, imdb='tt9999999')]
        self.advance()
        self.assertFalse(self.rows())
        for item in (movie, tv):
            with self.assertRaises(library.Problem):
                self.app.change(send(item))
        self.batches['episodes'] = [dict(EPISODE, hash='3' * 40, year=1999)]
        self.advance(1200)
        only, = self.rows()
        self.assertEqual(self.app.snapshot()['shelf'][only['id']]['year'], 1999)

    def test_same_hash_in_both_formats_is_never_offered(self):
        self.batches['episodes'] = [dict(EPISODE, hash=FILM_ROW['hash'])]
        self.enable(FILM, TV)
        self.assertFalse(self.rows())

    def test_anime_and_film_hash_collision_blocks_both_until_conflict_clears(self):
        self.app.change(dict(action='follow', id=SHOW['id']))
        self.batches['films'] = [dict(FILM_ROW, hash=SEND['hash'])]
        self.enable(FILM)
        self.assertFalse(self.rows())
        self.assertFalse(self.app.snapshot()['matches'])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.app.change(dict(action='auto_releases', enabled=False))
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])

    def test_movie_import_and_anime_cannot_claim_same_hash_discard_restores_anime(self):
        self.app.change(dict(action='follow', id=SHOW['id']))
        self.app.poll()
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])
        self.save(FILM)
        manual = self.imported(FILM_NAME, SEND['hash'][0])
        state = self.app.snapshot()
        self.assertFalse(state['matches'])
        conflict, = state['imports']
        self.assertTrue(conflict['ambiguous'])
        self.assertIn('conflicting', conflict['reason'])
        for payload in (manual, SEND):
            with self.assertRaises(library.Problem):
                self.app.change(payload)
        self.add.assert_not_called()
        self.app.change(dict(action='discard', hash=manual['hash']))
        self.app.change(SEND)
        self.add.assert_called_once_with(SEND['hash'])

    def test_movie_import_rechecks_hash_if_anime_arrives_during_vpn_probe(self):
        self.save(FILM)
        manual = self.imported(FILM_NAME, SEND['hash'][0])
        self.assertFalse(self.app.snapshot()['imports'][0]['ambiguous'])
        self.app.change(dict(action='follow', id=SHOW['id']))

        def update():
            self.vpn.side_effect = None
            self.app.poll()
            return True

        self.vpn.side_effect = update
        with self.assertRaises(library.Problem):
            self.app.change(manual)
        self.assertTrue(self.app.snapshot()['imports'][0]['ambiguous'])
        self.assertIsNone(self.app.snapshot()['pending'])
        self.add.assert_not_called()

    def test_import_conflicts_include_other_formats_unknown_titles_and_quality(self):
        self.enable(FILM, TV)
        other_format = self.imported(FILM_NAME, '2')
        other_quality = self.imported(FILM_NAME.replace('1080p', '720p'), '1')
        unknown = self.imported(TV_NAME, '3')
        self.batches['films'].append(dict(FILM_ROW, hash='3' * 40, name='Different movie'))
        self.advance()
        state = self.app.snapshot()
        self.assertFalse(state['suggestions'])
        self.assertEqual([r['ambiguous'] for r in state['imports']], [True, True, True])
        for payload in (other_format, other_quality, unknown):
            with self.assertRaises(library.Problem):
                self.app.change(payload)
        self.add.assert_not_called()

    def test_matching_import_gets_one_review_and_rejects_new_conflicting_source_label(self):
        self.enable(FILM)
        manual = self.imported(FILM_NAME)
        self.assertFalse(self.rows())
        self.assertFalse(self.app.snapshot()['imports'][0]['ambiguous'])
        self.batches['films'] = [dict(FILM_ROW, imdb='tt9999999')]
        self.advance()
        self.assertTrue(self.app.snapshot()['imports'][0]['ambiguous'])
        with self.assertRaises(library.Problem):
            self.app.change(manual)
        self.add.assert_not_called()

    def chart_dates(self, *episodes):
        videos = [dict(season=2, episode=n, released=datetime.fromtimestamp(t, timezone.utc).isoformat())
                  for n, t in episodes]
        entry = dict(type='series', id=SERIES['id'], name=TV['title'], year=TV['year'], videos=videos)
        with patch.object(sources, '_fetch', return_value={'metas': [entry]}), \
                patch.object(sources.time, 'time', return_value=self.now.return_value):
            chart = sources.screen('series')
        self.screen.side_effect = lambda kind: [MOVIE] if kind == 'movie' else chart
        self.app.change(dict(action='charts', enabled=True))

    def test_second_future_episode_is_held_even_when_omitted_from_the_phone_preview(self):
        self.chart_dates((3, NOW + 30), (4, NOW + 90))
        self.enable(TV)
        state = self.app.snapshot()
        chart, = state['charts']['series']
        self.assertNotIn('schedule', chart)
        self.assertEqual([r['episode'] for r in chart['episodes']], [3])
        episode, = self.rows()
        self.assertIn('date', episode['reason'])
        manual = self.imported(TV_NAME, '9')
        self.assertIn('date', self.app.snapshot()['imports'][0]['reason'])
        self.assertNotIn('schedule', self.path.read_text())
        self.now.return_value += 31
        for payload in (manual, send(episode)):
            with self.assertRaises(library.Problem):
                self.app.change(payload)
        self.add.assert_not_called()
        before = self.app.status()['revision']
        self.now.return_value = NOW + 90
        self.assertNotEqual(before, self.app.status()['revision'])
        self.assertFalse(self.app.snapshot()['imports'][0]['reason'])
        self.assertFalse(self.rows()[0]['reason'])
        self.app.change(send(episode))
        self.add.assert_called_once_with(episode['hash'])

    def test_conflicting_dates_revoke_earlier_approvals_until_a_clean_refresh(self):
        self.enable(TV)
        episode, = self.rows()
        manual = self.imported(TV_NAME, '9')
        self.chart_dates((4, NOW - 60), (4, NOW + 60), (4, NOW - 60))
        self.app.poll()
        self.assertIn('Conflicting', self.rows()[0]['reason'])
        self.assertIn('Conflicting', self.app.snapshot()['imports'][0]['reason'])
        for payload in (manual, send(episode)):
            with self.assertRaises(library.Problem):
                self.app.change(payload)
        self.add.assert_not_called()
        self.chart_dates((4, NOW - 60))
        self.advance(21600)
        self.app.change(manual)
        self.add.assert_called_once_with(manual['hash'])

    def test_long_series_checks_future_dates_and_conflicts_beyond_preview_limit(self):
        self.enable(TV)
        episode, = self.rows()
        manual = self.imported(TV_NAME, '9')
        for count in (99, 100, 101):
            # Put the critical episode last, outside the old 100-entry bound.
            self.chart_dates(*[(n + 5, NOW - 60) for n in range(count - 1)], (4, NOW + 86400))
            self.advance(21600)
            chart, = self.app.snapshot()['charts']['series']
            self.assertNotIn('schedule', chart)
            self.assertLessEqual(len(chart.get('episodes', [])), 2)
            for item in [self.rows()[0], self.app.snapshot()['imports'][0]]:
                self.assertIn('date', item['reason'])
            for payload in (manual, send(episode)):
                with self.assertRaises(library.Problem):
                    self.app.change(payload)
        self.chart_dates((4, NOW + 100), *[(n + 5, NOW - 60) for n in range(99)], (4, NOW - 60))
        self.advance(21600)
        self.assertIn('Conflicting', self.rows()[0]['reason'])
        self.add.assert_not_called()

    def test_future_and_conflicting_dates_survive_restart_and_eviction_for_saved_titles(self):
        self.chart_dates((4, NOW + 86400), (5, NOW + 20), (5, NOW + 21))
        self.app.poll()  # The owner saves the show after this chart arrives.
        self.batches['episodes'].append(dict(EPISODE, episode=5, hash='3' * 40))
        self.enable(TV)
        episode = self.rows()[0]
        manual = self.imported(TV_NAME, '9')
        self.chart_dates()
        self.advance(21600)
        self.screen.side_effect = lambda kind: [MOVIE if kind == 'movie' else dict(SERIES, title='Other')]
        self.advance(21600)
        self.app = library.Library(self.path)
        self.assertIn('date', self.app.snapshot()['imports'][0]['reason'])
        self.app.poll()
        self.app.change(dict(action='charts', enabled=False))
        reasons = {r['episode']: r['reason'] for r in self.rows()}
        self.assertIn('date', reasons[4])
        self.assertIn('Conflicting', reasons[5])
        for payload in (manual, send(episode)):
            with self.assertRaises(library.Problem):
                self.app.change(payload)
        self.assertNotIn('schedule', self.path.read_text())
        self.add.assert_not_called()
        self.app.change(dict(action='remove_title', id=episode['id']))
        self.assertFalse(json.loads(self.path.read_text()).get('date_holds'))

    def test_schedule_and_persistence_overflow_require_positive_dates_for_this_series_only(self):
        self.chart_dates(*[(n, NOW + 90000) for n in range(1, 102)])
        self.enable(TV, FILM)
        key = next(r['id'] for r in self.rows() if r['source'] == 'episodes')
        self.assertIsNone(json.loads(self.path.read_text())['date_holds'][key])
        self.chart_dates(*[(4, NOW - 1)] * 2049)
        self.advance(21600)
        movie, episode = self.rows()
        self.assertFalse(movie['reason'])
        self.assertIn('too large', episode['reason'])
        with self.assertRaises(library.Problem):
            self.app.change(send(episode))
        self.chart_dates((4, NOW - 1))
        self.advance(21600)
        self.assertTrue(all(not r['reason'] for r in self.rows()))
        self.add.assert_not_called()

    def test_failed_hold_write_still_blocks_sends_and_retries_with_next_owner_change(self):
        self.enable(TV)
        episode, = self.rows()
        self.chart_dates((4, NOW + 3600))
        with patch.object(library, '_commit', side_effect=OSError):
            self.app.poll()
        self.assertTrue(self.app.snapshot()['sources']['series']['failed'])
        with self.assertRaises(library.Problem):
            self.app.change(send(episode))
        self.app.change(dict(action='charts', enabled=False))
        self.assertIn(episode['id'], json.loads(self.path.read_text())['date_holds'])
        self.add.assert_not_called()

    def test_ambiguous_film_ids_and_yearless_tv_before_premiere_cannot_send(self):
        self.batches['films'].append(dict(FILM_ROW, imdb='tt9999999', hash='3' * 40))
        self.enable(FILM, dict(TV, year=2099))
        episode, = self.rows()
        self.assertEqual(episode['source'], 'episodes')
        self.assertIn('date', episode['reason'])
        with self.assertRaises(library.Problem):
            self.app.change(send(episode))

    def test_empty_watchlist_and_turn_off_races_cancel_active_results(self):
        self.enable()
        self.read.assert_not_called()
        self.save(FILM)
        self.app.poll()
        row, = self.rows()
        self.app.change(dict(action='remove_title', id=row['id']))
        self.assertFalse(self.rows())
        self.assertFalse(self.app.cache['films'])
        started, resume = Event(), Event()

        def delayed(source):
            started.set()
            resume.wait(3)
            return self.batches[source]
        self.save(FILM)
        self.read.side_effect = delayed
        with ThreadPoolExecutor(1) as workers:
            task = workers.submit(self.app.poll)
            self.assertTrue(started.wait(1))
            self.app.change(dict(action='auto_releases', enabled=False))
            self.app.change(dict(action='auto_releases', enabled=True))
            resume.set()
            task.result(2)
        self.assertFalse(self.rows())
        self.assertNotIn('checked', self.app.snapshot()['sources']['films'])
        with self.assertRaises(library.Problem):
            self.app.change(send(row))

    def test_failed_movie_feed_blocks_its_previous_match_only(self):
        self.app.change(dict(action='follow', id=SHOW['id']))
        self.enable(FILM, TV)
        movie, tv = self.rows()
        self.read.side_effect = library.bridge.SourceError()
        self.advance()
        self.assertTrue(self.app.snapshot()['sources']['films']['failed'])
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])
        self.assertIn('successful', next(r['reason'] for r in self.rows() if r['source'] == 'films'))
        with self.assertRaises(library.Problem):
            self.app.change(send(movie))
        self.app.change(send(tv))
        self.read.side_effect = self.batches.get
        self.advance()
        self.app.change(send(movie))
        self.assertEqual(self.add.call_count, 2)

    def test_zero_seeds_future_air_times_and_stale_observations_hold_sends(self):
        self.screen.side_effect = lambda kind: [MOVIE if kind == 'movie' else
            dict(SERIES, episodes=[dict(season=2, episode=4, air_at=NOW + 60)])]
        self.app.change(dict(action='charts', enabled=True))
        self.batches['films'] = [dict(FILM_ROW, seeders=0), FILM_ROW]
        self.enable(FILM, TV)
        movie, tv = self.rows()
        self.assertIn('seeder', movie['reason'])
        self.assertIn('date', tv['reason'])
        for r in (movie, tv):
            with self.assertRaises(library.Problem):
                self.app.change(send(r))
        before = self.app.status()['revision']
        self.now.return_value += 61
        self.assertNotEqual(before, self.app.status()['revision'])
        self.assertFalse(self.rows()[0]['reason'])
        self.batches['films'] = [dict(FILM_ROW, hash='4' * 40, name='Another')]
        self.advance(1200)
        self.assertIn('reappear', next(r['reason'] for r in self.rows() if r['source'] == 'films'))
        with self.assertRaises(library.Problem):
            self.app.change(send(movie))
        self.add.assert_not_called()

    def test_movie_and_episode_keep_initial_post_time_and_refresh_availability(self):
        self.enable(FILM, TV)
        self.batches['films'] = [dict(FILM_ROW, published=NOW, seeders=5)]
        self.batches['episodes'] = [dict(EPISODE, published=NOW + 10)]
        self.advance(1800)
        current = {row['source']: row for row in self.rows()}
        for key, initial in [('films', FILM_ROW), ('episodes', EPISODE)]:
            self.assertEqual(current[key]['published'], initial['published'])
            self.assertEqual(current[key]['last_seen'], NOW + 1800)
            self.assertFalse(current[key]['reason'])
        self.assertEqual(current['films']['seeders'], 5)
        self.add.assert_not_called()

    def test_vpn_loss_and_changes_between_tap_and_send_block_approval(self):
        self.enable(FILM)
        payload = send(self.rows()[0])
        self.vpn.return_value = False
        with self.assertRaises(library.Problem):
            self.app.change(payload)
        self.app.poll()
        self.read.assert_called_once()
        self.vpn.return_value = True
        self.app.poll()

        def disconnect():
            self.app.change(dict(action='auto_releases', enabled=False))
            return True
        self.vpn.side_effect = disconnect
        with self.assertRaises(library.Problem):
            self.app.change(payload)
        self.add.assert_not_called()

    def test_pending_recovery_survives_disabling_feeds_without_replay(self):
        self.app.change(dict(action='follow', id=SHOW['id']))
        self.enable(FILM, TV)
        movie, tv = self.rows()
        self.add.side_effect = library.bridge.QueueError()
        with self.assertRaises(library.Problem):
            self.app.change(send(movie))
        for req in (send(tv), SEND):
            with self.assertRaises(library.Problem):
                self.app.change(req)
        self.app.change(dict(action='auto_releases', enabled=False))
        again = library.Library(self.path)
        entry = again.snapshot()['pending']
        again.change(dict(action='check', hash=entry['hash'], decision=entry['decision']))
        self.assertEqual(again.snapshot()['history'][0]['hash'], movie['hash'])
        self.add.assert_called_once_with(movie['hash'], category='movie')
        self.listed.assert_called_once_with(movie['hash'])

    def test_long_pass_defers_extra_checks_and_wakes_the_worker(self):
        with patch.object(library, 'monotonic', side_effect=[0, 181]):
            self.enable(FILM)
        self.read.assert_not_called()
        self.assertTrue(self.app.wake.is_set())
        self.app.poll()
        self.assertEqual(len(self.rows()), 1)
