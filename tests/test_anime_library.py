"""End-to-end owner decisions against dummy feeds, a fake clock and a fake queue."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / 'modules/anime/app'
with patch.object(sys, 'path', [str(APP), *sys.path]):
    import library

NOW = 1800000000
SHOW = dict(id='45', title='Moonlight Part 2', aliases=['Tsuki 2'], episode=1,
            air_at=NOW - 1000, description='An imaginary series', popularity=100)
SUB = dict(title='Tsuki 2', aliases=[], episode=1, sub_at=NOW - 500, delayed=False)
FILE = dict(title='[East] Moonlight Part 2 - 01 [1080p] [ENG Subs].mkv', hash='e' * 40,
            seeders=9, published=NOW - 400)
SEND = dict(action='queue', id='45', episode=1, hash=FILE['hash'])


class AnimeLibraryTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.path = Path(self.stack.enter_context(tempfile.TemporaryDirectory())) / 'owner.json'
        self.app = library.Library(self.path)
        self.now = self.stack.enter_context(patch.object(library, 'time', Mock(time=Mock(return_value=NOW)))).time
        self.vpn = self.stack.enter_context(patch.object(library, 'vpn_ready', return_value=True))
        self.send = self.stack.enter_context(patch.object(library.bridge, 'add'))
        self.listed = self.stack.enter_context(patch.object(library.bridge, 'listed', return_value=False))
        self.catalog = self.stack.enter_context(patch.object(library.bridge, 'catalog', return_value=[SHOW]))
        self.subs = self.stack.enter_context(patch.object(library.bridge, 'subs', return_value=[SUB]))
        self.files = self.stack.enter_context(patch.object(library.bridge, 'releases', return_value=[FILE]))

    def follow(self):
        self.app.poll()
        self.app.change(dict(action='follow', id='45'))
        self.app.poll()

    def test_metadata_only_until_explicit_approval_and_throttled_per_source(self):
        self.vpn.return_value = False
        self.app.poll()
        self.catalog.assert_not_called()
        self.vpn.return_value = True
        self.app.poll()
        self.files.assert_not_called()
        self.subs.assert_not_called()
        self.assertFalse(self.path.exists())
        self.follow()
        for seconds in (1, 300, 599, 600, 1200):
            self.now.return_value = NOW + seconds
            self.app.poll()
        self.assertEqual(self.files.call_count, 3)
        self.catalog.assert_called_once_with(NOW)
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])
        self.app.change(dict(action='unfollow', id='45'))
        self.assertEqual(self.app.snapshot()['matches'], [])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()

    def test_conflicting_aliases_and_delays_never_create_false_estimate(self):
        join = library.with_estimates
        self.assertEqual(list(join([SHOW], [SUB]))[0]['sub_at'], SUB['sub_at'])
        other = dict(SHOW, id='46', title='Different')
        self.assertEqual(list(join([SHOW, other], [SUB])), [SHOW, other])
        row = list(join([SHOW], [SUB, dict(SUB, sub_at=NOW + 500, delayed=True)]))[0]
        self.assertTrue(row['delayed'])
        self.assertNotIn('sub_at', row)
        self.assertEqual(list(join([SHOW], [dict(SUB, episode=2)])), [SHOW])

    def test_tokens_are_private_and_failure_keeps_known_delays(self):
        self.subs.return_value = [dict(SUB, delayed=True)]
        self.app.change(dict(action='connect', token='fixture-only'))
        self.follow()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('fixture-only', json.dumps(self.app.snapshot()))
        self.assertFalse(self.app.snapshot()['matches'][0]['eligible'])
        self.now.return_value = NOW + 1800
        self.subs.side_effect = library.bridge.SourceError()
        self.app.poll()
        info = self.app.snapshot()
        self.assertTrue(info['shows'][0]['delayed'])
        self.assertTrue(info['sources']['subs']['failed'])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()
        self.app.change(dict(action='disconnect'))
        self.assertNotIn('fixture-only', self.path.read_text())
        self.assertNotIn('sub_at', self.app.snapshot()['shows'][0])

    def test_delay_or_conflict_survives_missing_rows_and_restart_until_positive_update(self):
        self.app.change(dict(action='connect', token='fixture-only'))
        self.subs.return_value = [dict(SUB, delayed=True)]
        self.follow()
        for estimate in ([], [dict(SUB, episode=2)]):
            self.subs.return_value = estimate
            self.now.return_value += 1800
            self.app.poll()
            self.assertIn('delayed', self.app.snapshot()['matches'][0]['reason'])
        self.subs.return_value = [dict(SUB, sub_at=NOW + n) for n in (7000, 8000)]
        self.now.return_value += 1800
        self.app.poll()
        self.assertTrue(self.app.snapshot()['shows'][0]['unresolved'])
        self.subs.return_value = []
        self.app = library.Library(self.path)
        self.now.return_value += 3600
        self.app.poll()
        self.assertIn('Conflicting', self.app.snapshot()['matches'][0]['reason'])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()
        self.subs.return_value = [SUB]
        self.now.return_value += 1800
        self.app.poll()
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])

    def test_future_sub_estimate_is_retained_when_row_goes_missing(self):
        self.app.change(dict(action='connect', token='fixture-only'))
        self.subs.return_value = [dict(SUB, sub_at=NOW + 1900)]
        self.follow()
        self.subs.return_value = []
        self.now.return_value += 1800
        self.app.poll()
        self.assertIn('sub time', self.app.snapshot()['matches'][0]['reason'])
        marker = self.app.status()['revision']
        self.now.return_value += 100
        self.assertNotEqual(marker, self.app.status()['revision'])
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])

    def test_provider_delay_on_absolute_number_survives_offset_edit_empty_poll_and_restart(self):
        self.files.return_value = [dict(FILE, title='[East] Tsuki 2 - 13 [1080p] [ENG Subs].mkv')]
        self.subs.return_value = [dict(SUB, episode=13, delayed=True)]
        self.app.change(dict(action='connect', token='fixture-only'))
        self.follow()
        self.app.change(dict(action='preferences', id='45', offset=12, alias='Tsuki 2'))
        row, = self.app.snapshot()['matches']
        self.assertEqual(row['episode'], 1)
        self.assertIn('delayed', row['reason'])
        self.app = library.Library(self.path)
        for batch in ([], [SUB]):
            self.subs.return_value = batch
            self.now.return_value += 1800
            self.app.poll()
            self.assertFalse(self.app.snapshot()['matches'][0]['eligible'])
            with self.assertRaises(library.Problem):
                self.app.change(SEND)
        self.send.assert_not_called()
        self.subs.return_value = [dict(SUB, episode=13)]
        self.now.return_value += 1800
        self.app.poll()
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])
        self.app.change(SEND)
        self.send.assert_called_once_with(SEND['hash'])

    def test_offset_keeps_relative_delay_and_checks_conflicting_absolute_estimate(self):
        self.files.return_value = [dict(FILE, title='[East] Moonlight Part 2 - 13')]
        self.subs.return_value = [dict(SUB, delayed=True)]
        self.app.change(dict(action='connect', token='fixture-only'))
        self.follow()
        self.app.change(dict(action='preferences', id='45', offset=12))
        self.assertIn('delayed', self.app.snapshot()['matches'][0]['reason'])
        self.subs.return_value = [dict(SUB, episode=13)]
        self.now.return_value += 1800
        self.app.poll()
        self.assertIn('Conflicting', self.app.snapshot()['matches'][0]['reason'])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()

    def test_provider_alias_and_disagreement_between_numberings_survive_missing_rows(self):
        self.files.return_value = [dict(FILE, title='[East] A Release Alias - 13')]
        alt = dict(SUB, title='A Release Alias', episode=13)
        self.subs.return_value = [SUB, dict(alt, sub_at=NOW - 10)]
        self.app.change(dict(action='connect', token='fixture-only'))
        self.follow()
        self.app.change(dict(action='preferences', id='45', offset=12, alias=alt['title']))
        self.assertIn('Conflicting', self.app.snapshot()['matches'][0]['reason'])
        self.app = library.Library(self.path)
        self.subs.return_value = []
        self.app.poll()
        self.assertIn('Conflicting', self.app.snapshot()['matches'][0]['reason'])
        self.subs.return_value = [SUB, alt]
        self.now.return_value += 1800
        self.app.poll()
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])
        self.send.assert_not_called()

    def test_release_alias_cannot_override_a_different_catalog_titles_delay(self):
        other = dict(SHOW, id='46', title='Other show', aliases=[])
        rows = library.with_estimates([SHOW, other], [dict(SUB, delayed=True)], {'46': {'alias': 'Tsuki 2'}})
        first, second = rows
        self.assertTrue(first['delayed'])
        self.assertNotIn('delayed', second)

    def test_disconnect_cancels_retained_token_even_after_reconnecting(self):
        self.app.change(dict(action='connect', token='fixture-only'))
        def fetch(token, now, *, active):
            self.assertTrue(active())
            self.app.change(dict(action='disconnect'))
            self.app.change(dict(action='connect', token=token))
            self.assertFalse(active())
            return [dict(SUB, delayed=True)]
        self.subs.side_effect = fetch
        self.app.poll()
        snap = self.app.snapshot()
        self.assertNotIn('checked', snap['sources']['subs'])
        self.assertNotIn('delayed', snap['shows'][0])

    def test_worker_age_pauses_approvals_while_slow_source_leaves_library_readable(self):
        self.follow()
        waiting, resume = Event(), Event()
        def slow():
            waiting.set()
            self.assertTrue(resume.wait(3))
            return [FILE]
        self.files.side_effect = slow
        self.now.return_value += 600
        with ThreadPoolExecutor(max_workers=2) as pool:
            poll = pool.submit(self.app.poll)
            try:
                self.assertTrue(waiting.wait(2))
                info = pool.submit(self.app.snapshot).result(timeout=1)
                self.assertTrue(info['sources']['releases']['busy'])
                self.assertFalse(info['healthy'])
                self.assertIn('worker', info['pause'])
                self.assertEqual(self.app.status()['last_poll'], NOW)
                with self.assertRaises(library.Problem):
                    self.app.change(SEND)
                self.send.assert_not_called()
            finally:
                resume.set()
            poll.result(timeout=2)
        self.assertTrue(self.app.status()['healthy'])
        self.assertEqual(self.app.status()['last_poll'], NOW + 600)
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])

    def test_marker_avoids_snapshot_and_summary_loads_only_for_one_series(self):
        self.catalog.return_value = [dict(SHOW, id=str(i), description='x' * 320) for i in range(1, 401)]
        self.app.poll()
        data = self.app.snapshot()
        self.assertNotIn('description', json.dumps(data))
        self.assertEqual(self.app.summary('1'), {'description': 'x' * 320})
        self.assertIsNone(self.app.summary('999'))
        with patch.object(self.app, '_options', side_effect=AssertionError):
            self.now.return_value += 30
            self.app.poll()
            marker = self.app.status()
            self.assertLess(len(json.dumps(marker)), 512)
            self.assertEqual(marker['revision'], data['revision'])
            self.assertEqual(marker['sources']['catalog']['checked'], NOW)
            self.app.change(dict(action='follow', id='45'))
            self.assertNotEqual(self.app.status()['revision'], data['revision'])
        self.assertNotEqual(library.Library(self.path).status()['revision'], data['revision'])

    def test_block_early_broadcast_and_estimated_sub_then_allow_after_both(self):
        self.catalog.return_value = [dict(SHOW, air_at=NOW + 60)]
        self.subs.return_value = [dict(SUB, sub_at=NOW + 200)]
        self.app.change(dict(action='connect', token='fixture-only'))
        self.follow()
        for delta, message in [(0, 'broadcast'), (100, 'sub time')]:
            self.now.return_value = NOW + delta
            self.assertIn(message, self.app.snapshot()['matches'][0]['reason'])
            with self.assertRaises(library.Problem):
                self.app.change(SEND)
        self.send.assert_not_called()
        self.now.return_value = NOW + 201
        self.app.change(SEND)
        self.send.assert_called_once_with(FILE['hash'])

    def test_source_failure_stale_results_invalid_request_and_vpn_loss_block_sends(self):
        self.follow()
        for fields in (dict(id='46'), dict(hash='b' * 40), dict(episode=2), dict(episode=True),
                       dict(hash='https://invalid.example/')):
            with self.assertRaises(library.Problem):
                self.app.change({**SEND, **fields})
        self.now.return_value = NOW + 1201
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.files.side_effect = library.bridge.SourceError()
        self.app.poll()
        self.assertTrue(self.app.snapshot()['sources']['releases']['failed'])
        self.assertFalse(self.app.snapshot()['matches'][0]['eligible'])
        self.now.return_value += 601
        self.files.side_effect = None
        self.app.poll()
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])
        self.vpn.return_value = False
        with self.assertRaisesRegex(library.Problem, 'VPN'):
            self.app.change(SEND)
        self.send.assert_not_called()

    def test_cache_rollover_and_conflicts_across_refreshes(self):
        self.follow()
        self.files.return_value = [dict(FILE, hash='c' * 40, title='[East] Tsuki 2 - 01 [Signs Only]')]
        self.now.return_value += 600
        self.app.poll()
        self.assertEqual([r['eligible'] for r in self.app.snapshot()['matches']], [True, False])
        self.files.return_value = [dict(FILE, title='[East] Different - 01')]
        self.now.return_value += 600
        self.app.poll()
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()
        self.assertEqual(library.recent_releases([FILE], [], NOW + 8 * 86400), [])

    def test_cache_bound_keeps_hash_conflicts_and_conservative_counts_together(self):
        recent = library.recent_releases
        unavailable = dict(FILE, seeders=0)
        self.assertEqual(recent([], [unavailable, FILE], NOW), [dict(unavailable, last_seen=NOW)])
        self.assertEqual(recent([unavailable], [FILE], NOW), [dict(FILE, last_seen=NOW)])
        newer = [dict(FILE, hash=f'{n:040x}', published=NOW - 1) for n in range(2499)]
        kept = recent([FILE], [*newer, dict(FILE, title='Other')], NOW)
        self.assertFalse(any(r['hash'] == FILE['hash'] for r in kept))

    def test_out_of_window_feed_keeps_previous_check_and_holds_sends_until_recovery(self):
        self.follow()
        self.files.return_value = [dict(FILE, published=NOW - 8 * 86400), dict(FILE, published=NOW + 901)]
        self.now.return_value += 600
        self.app.poll()
        state = self.app.snapshot()
        self.assertTrue(state['sources']['releases']['failed'])
        self.assertEqual(state['sources']['releases']['checked'], NOW)
        self.assertEqual(state['matches'][0]['last_seen'], NOW)
        self.assertFalse(state['matches'][0]['eligible'])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()
        self.files.return_value = [FILE, dict(FILE, published=NOW - 8 * 86400)]
        self.now.return_value += 600
        self.app.poll()
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])

    def test_reposted_timestamp_cannot_turn_an_old_release_into_a_new_broadcast(self):
        original = NOW - 86400
        self.files.return_value = [dict(FILE, published=original, seeders=0)]
        self.follow()
        self.now.return_value += 600
        self.files.return_value = [dict(FILE, seeders=8), dict(FILE, seeders=6, published=NOW)]
        self.app.poll()
        row, = self.app.snapshot()['matches']
        self.assertEqual((row['published'], row['seeders'], row['last_seen']), (original, 6, NOW + 600))
        self.assertIn('ahead of broadcast', row['reason'])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()

    def test_refresh_of_other_titles_does_not_refresh_hash_or_seeders(self):
        self.follow()
        self.files.return_value = [dict(FILE, hash='a' * 40, title='Other - 01')]
        self.now.return_value += 86400
        self.app.poll()
        row = self.app.snapshot()['matches'][0]
        self.assertEqual(row['last_seen'], NOW)
        self.assertIsNone(row['seeders'])
        self.assertFalse(row['eligible'])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()
        self.files.return_value = [dict(FILE, seeders=3)]
        self.now.return_value += 600
        self.app.poll()
        row = self.app.snapshot()['matches'][0]
        self.assertEqual(row['last_seen'], self.now.return_value)
        self.assertEqual(row['seeders'], 3)
        self.assertTrue(row['eligible'])

    def test_rebroadcast_does_not_approve_an_old_release(self):
        self.files.return_value = [dict(FILE, published=NOW - 86400)]
        self.follow()
        self.assertFalse(self.app.snapshot()['matches'][0]['eligible'])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()

    def test_concurrent_taps_queue_once_and_progress_survives_restart(self):
        self.follow()
        def tap(_):
            try:
                self.app.change(SEND)
                return True
            except library.Problem:
                return False
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(tap, range(4))), 1)
        self.send.assert_called_once_with(FILE['hash'])
        self.app.change(dict(action='progress', hash=FILE['hash'], watched=False, minutes=12))
        again = library.Library(self.path)
        again.poll()
        self.assertEqual(again.snapshot()['history'][0]['minutes'], 12)
        self.assertEqual(again.snapshot()['matches'], [])
        again.change(dict(action='forget', hash=FILE['hash']))
        self.assertTrue(again.snapshot()['matches'][0]['eligible'])
        self.assertEqual(self.send.call_count, 1)

    def test_history_edits_refresh_the_phone_without_reindexing_or_waking_provider_checks(self):
        self.follow()
        self.app.change(SEND)
        self.app.wake.clear()
        before = self.app.status()['revision']
        with patch.object(library, 'matches', side_effect=AssertionError):
            self.app.change(dict(action='progress', hash=FILE['hash'], watched=False, minutes=12))
            state = self.app.snapshot()
            self.assertNotEqual(state['revision'], before)
            self.assertEqual(state['history'][0]['minutes'], 12)
            self.assertFalse(state['matches'])
            self.app.change(dict(action='forget', hash=FILE['hash']))
            updated = self.app.snapshot()
            self.assertNotEqual(updated['revision'], state['revision'])
            self.assertTrue(updated['matches'][0]['eligible'])
        self.assertFalse(self.app.wake.is_set())
        self.send.assert_called_once_with(FILE['hash'])

    def test_failed_pending_write_never_contacts_queue(self):
        self.follow()
        with patch.object(library.os, 'replace', side_effect=OSError()), self.assertRaises(OSError):
            self.app.change(SEND)
        self.send.assert_not_called()
        self.assertIsNone(library.Library(self.path).snapshot()['pending'])

    def test_failed_history_write_survives_restart_and_reconciles_without_replay(self):
        self.follow()
        replace = library.os.replace
        def after_acceptance(src, dst):
            if self.send.called:
                raise OSError()
            replace(src, dst)
        with patch.object(library.os, 'replace', side_effect=after_acceptance), self.assertRaises(OSError):
            self.app.change(SEND)
        pending = self.app.snapshot()['pending']
        self.assertEqual(pending['hash'], SEND['hash'])
        again = library.Library(self.path)
        again.poll()
        self.assertEqual(again.snapshot()['pending'], pending)
        self.assertEqual(again.snapshot()['matches'], [])
        with self.assertRaises(library.Problem):
            again.change(SEND)
        self.listed.return_value = True
        again.change(dict(action='check', hash=SEND['hash'], decision=pending['decision']))
        self.listed.assert_called_once_with(SEND['hash'])
        self.send.assert_called_once_with(SEND['hash'])
        final = library.Library(self.path).snapshot()
        self.assertEqual(final['history'][0]['hash'], SEND['hash'])
        self.assertIsNone(final['pending'])

    def test_queue_io_permits_reads_and_edits_but_rejects_concurrent_decisions(self):
        self.follow()
        waiting, resume = Event(), Event()
        def slow(digest):
            self.assertEqual(library.Library(self.path).snapshot()['pending']['hash'], digest)
            waiting.set()
            self.assertTrue(resume.wait(3))
        self.send.side_effect = slow
        with ThreadPoolExecutor(max_workers=2) as pool:
            task = pool.submit(self.app.change, SEND)
            try:
                self.assertTrue(waiting.wait(2))
                info = pool.submit(self.app.snapshot).result(timeout=1)
                pending = info['pending']
                self.assertTrue(pending['busy'])
                self.assertFalse(info['matches'])
                for request in (SEND, dict(action='check', **pending), dict(action='dismiss', **pending)):
                    with self.assertRaises(library.Problem):
                        self.app.change(request)
                self.app.change(dict(action='unfollow', id='45'))
                self.listed.assert_not_called()
            finally:
                resume.set()
            task.result(timeout=2)
        info = library.Library(self.path).snapshot()
        self.assertFalse(info['following'])
        self.assertEqual(info['history'][0]['hash'], SEND['hash'])
        self.send.assert_called_once_with(SEND['hash'])

    def test_uncertain_send_requires_explicit_check_and_second_absence_to_clear(self):
        self.follow()
        self.send.side_effect = library.bridge.QueueError()
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        pending = self.app.snapshot()['pending']
        check = dict(action='check', hash=SEND['hash'], decision=pending['decision'])
        dismiss = dict(check, action='dismiss')
        for request in (dismiss, dict(check, decision='old'), dict(check, hash='1' * 40), SEND):
            with self.assertRaises(library.Problem):
                self.app.change(request)
        self.listed.assert_not_called()
        self.listed.side_effect = library.bridge.QueueError()
        with self.assertRaises(library.Problem):
            self.app.change(check)
        self.assertEqual(self.app.snapshot()['pending'], pending)
        self.listed.side_effect = None
        self.app.change(check)
        self.assertTrue(self.app.snapshot()['pending']['missing'])
        self.app.change(dismiss)
        self.assertIsNone(self.app.snapshot()['pending'])
        self.assertTrue(self.app.snapshot()['matches'][0]['eligible'])
        self.send.assert_called_once_with(SEND['hash'])
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        with self.assertRaises(library.Problem):
            self.app.change(check)  # The first decision cannot clear the second.
        check['decision'] = self.app.snapshot()['pending']['decision']
        self.app.change(check)
        self.listed.return_value = True
        self.app.change(dict(check, action='dismiss'))
        self.assertEqual(self.app.snapshot()['history'][0]['hash'], SEND['hash'])
        self.assertEqual(self.send.call_count, 2)

    def test_manual_numbering_and_block_superseded_candidates_or_queue_failures(self):
        self.follow()
        self.files.return_value = [dict(FILE, title='[East] Moonlight - 13', hash='f' * 40)]
        self.now.return_value += 600
        self.app.poll()
        self.app.change(dict(action='preferences', id='45', offset=12, alias='Moonlight', group='East'))
        self.assertEqual(len(self.app.snapshot()['matches']), 2)
        self.app.change(dict(action='preferences', id='45', offset=12, alias='', group='East'))
        with self.assertRaises(library.Problem):
            self.app.change(SEND)
        self.send.assert_not_called()
        self.app.change(dict(action='preferences', id='45', offset=0))
        self.send.side_effect = library.bridge.QueueError()
        with self.assertRaisesRegex(library.Problem, 'unconfirmed'):
            self.app.change(SEND)
        self.assertFalse(self.app.snapshot()['history'])

    def test_interrupted_write_does_not_commit_mutation_or_replace_existing_file(self):
        self.follow()
        before = self.path.read_bytes()
        with patch.object(library.os, 'replace', side_effect=OSError()), self.assertRaises(OSError):
            self.app.change(dict(action='unfollow', id='45'))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn('45', self.app.snapshot()['following'])
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            library.Library(self.path)
        self.path.chmod(0o600)
        self.path.write_text('{"version":42}')
        with self.assertRaises(ValueError):
            library.Library(self.path)
        self.assertEqual(self.path.read_text(), '{"version":42}')
