"""Only dummy local sockets, simulated workers and synthetic provider replies."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

APP = Path(__file__).resolve().parents[1] / 'modules/anime/app'
with patch.object(sys, 'path', [str(APP), *sys.path]):
    import bridge
    import bridge_client as client
    import ipc


class BridgeTests(unittest.TestCase):
    def test_recent_media_accepts_only_two_parameterless_reads_through_the_vpn(self):
        with patch.object(bridge, 'vpn_ready', return_value=True) as ready, \
                patch.object(bridge.film_feed, 'latest', return_value=[1]) as films, \
                patch.object(bridge.show_feed, 'latest', return_value=[2]) as episodes, \
                patch.object(client, '_call', side_effect=lambda action: bridge.dispatch(dict(action=action))) as rpc:
            self.assertEqual(client.latest('films'), [1])
            self.assertEqual(client.latest('episodes'), [2])
            for source in ('episodes', 'films'):
                for field in ('token', 'title', 'url', 'imdb', 'query', 'digest'):
                    with self.assertRaises(ValueError):
                        bridge.dispatch({'action': source, field: 'untrusted'})
            for arg in ('add', 'week', {}, 'https://example.invalid'):
                with self.assertRaises(client.SourceError):
                    client.latest(arg)
            self.assertEqual(rpc.call_args_list, [call('films'), call('episodes')])
            ready.return_value = False
            for source in ('episodes', 'films'):
                with self.assertRaises(bridge.sources.SourceError):
                    bridge.dispatch({'action': source})
            films.assert_called_once_with()
            episodes.assert_called_once_with()

    def test_screen_only_passes_fixed_kinds_and_requires_vpn(self):
        with patch.object(bridge, 'vpn_ready', return_value=True) as ready, \
                patch.object(bridge.sources, 'screen', return_value=[]) as read, \
                patch.object(client, '_call', side_effect=lambda action, **fields: bridge.dispatch(
                    dict(action=action, **fields))) as rpc:
            for kind in ('movie', 'series'):
                self.assertEqual(client.screen(kind), [])
            self.assertEqual(read.call_args_list, [call('movie'), call('series')])
            self.assertEqual(rpc.call_args_list, [call('screen', kind='movie'), call('screen', kind='series')])
            rpc.reset_mock()
            read.reset_mock()
            for kind in ('tv', None, 'movie/title', ['movie'], 'https://example.invalid'):
                with self.assertRaises(client.SourceError):
                    client.screen(kind)
                with self.assertRaises(ValueError):
                    bridge.dispatch(dict(action='screen', kind=kind))
            rpc.assert_not_called()
            for extra in ('token', 'url', 'query'):
                with self.assertRaises(ValueError):
                    bridge.dispatch({'action': 'screen', 'kind': 'movie', extra: 'private'})
            ready.return_value = False
            with self.assertRaises(bridge.sources.SourceError):
                bridge.dispatch(dict(action='screen', kind='movie'))
            read.assert_not_called()

    def test_movie_add_uses_same_queue_operation_without_changing_tv_or_list_requests(self):
        digest = 'a' * 40
        with patch.object(client, '_call', return_value=True) as rpc:
            client.add(digest)
            client.add(digest, category='tv')
            client.add(digest, category='movie')
            client.listed(digest)
            self.assertEqual(rpc.call_args_list, [
                call('add', digest=digest), call('add', digest=digest),
                call('add', digest=digest, category='movie'), call('listed', digest=digest)])
        with patch.object(bridge, 'vpn_ready', return_value=True) as ready, \
                patch.object(bridge.queue_client, 'add') as submit, \
                patch.object(bridge.queue_client, 'listed') as listed, \
                patch.object(client, '_call') as rpc:
            for category in ('Movies', None, 'tv/', ['movie'], 'series', 'movie\n'):
                with self.assertRaises(client.QueueError):
                    client.add(digest, category=category)
                with self.assertRaises(ValueError):
                    bridge.dispatch(dict(action='add', digest=digest, category=category))
            rpc.assert_not_called()
            for request in (dict(action='add', digest=digest, category='movie', title='untrusted'),
                            dict(action='listed', digest=digest, category='movie'),
                            dict(action='add', digest=digest + '&tr=bad', category='movie')):
                with self.assertRaises(ValueError):
                    bridge.dispatch(request)
            self.assertTrue(bridge.dispatch(dict(action='add', digest=digest, category='movie')))
            ready.return_value = False
            with self.assertRaises(bridge.sources.SourceError):
                bridge.dispatch(dict(action='add', digest=digest, category='movie'))
            submit.assert_called_once_with(digest, category='movie')
            listed.assert_not_called()

    def test_fixed_operations_reject_arbitrary_destinations_and_require_vpn(self):
        digest = 'a' * 40
        with patch.object(bridge, 'vpn_ready', return_value=True) as ready, \
                patch.object(bridge.queue_client, 'add') as submit, \
                patch.object(bridge.queue_client, 'listed', return_value=False) as listed, \
                patch.object(bridge.sources, '_fetch', side_effect=AssertionError):
            for request in ({'action': 'clear'}, {'action': 'add', 'digest': digest, 'url': 'ignored'},
                            {'action': 'add', 'digest': digest + 'x'}, {'action': 'listed', 'digest': '*'},
                            {'action': 'catalog', 'now': 0}, {'action': 'releases', 'query': 'other'}):
                with self.assertRaises(ValueError):
                    bridge.dispatch(request)
            submit.assert_not_called()
            listed.assert_not_called()
            self.assertTrue(bridge.dispatch({'action': 'add', 'digest': digest}))
            self.assertFalse(bridge.dispatch({'action': 'listed', 'digest': digest}))
            ready.return_value = False
            with self.assertRaises(bridge.sources.SourceError):
                bridge.dispatch({'action': 'add', 'digest': digest})
            submit.assert_called_once_with(digest)
            listed.assert_called_once_with(digest)

    def test_screen_worker_has_a_separate_short_deadline(self):
        with patch.object(bridge.subprocess, 'run', side_effect=subprocess.TimeoutExpired('worker', 12)) as launch:
            with self.assertRaises(subprocess.TimeoutExpired):
                bridge.bounded_call(b'{"action":"screen","kind":"series"}')
            self.assertEqual(launch.call_args.kwargs['timeout'], 12)

    def test_stalled_worker_cannot_get_unlimited_time_or_put_token_in_argv(self):
        body = json.dumps(dict(action='week', token='fixture-only', offset=-1, now=1)).encode()
        with patch.object(bridge.subprocess, 'run', side_effect=subprocess.TimeoutExpired('worker', 20)) as launch:
            with self.assertRaises(subprocess.TimeoutExpired):
                bridge.bounded_call(body)
            self.assertEqual(launch.call_args.kwargs['timeout'], 20)
            self.assertEqual(launch.call_args.kwargs['input'], body)
            self.assertNotIn('fixture-only', str(launch.call_args.args))
        with patch.object(bridge.subprocess, 'run', side_effect=AssertionError), bridge._QUEUE:
            with self.assertRaises(ValueError):
                bridge.bounded_call(b'{"action":"add"}')

    def test_first_week_disconnect_cancels_remaining_requests(self):
        with patch.object(client, '_call', return_value=[]) as request:
            with self.assertRaises(client.SourceError):
                client.subs('fixture-only', 12, active=Mock(side_effect=[True, False]))
            request.assert_called_once_with('week', token='fixture-only', now=12, offset=-1)

    def test_deadline_includes_a_trickling_response_and_partial_json_never_confirms(self):
        with patch.object(ipc, 'connect') as connect, patch.object(client.time, 'monotonic', side_effect=[0, 1, 90]):
            stream = connect.return_value.__enter__.return_value
            stream.recv.return_value = b't'
            with self.assertRaises(client.QueueError):
                client.add('a' * 40)
            stream.recv.assert_called_once()
        for answer in (b'', b'null', b'1', b'{}', b'false', b'tru'):
            with patch.object(ipc, 'connect') as connect:
                connect.return_value.__enter__.return_value.recv.side_effect = [answer, b'']
                with self.assertRaises(client.QueueError):
                    client.add('a' * 40)

    def test_linux_peer_uid_required_and_stale_files_preserved(self):
        sock = Mock()
        with patch.object(ipc.socket, 'SO_PEERCRED', 17, create=True):
            for uid in (os.getuid(), os.getuid() + 1):
                sock.getsockopt.return_value = struct.pack('3i', 4, uid, 10)
                self.assertEqual(ipc.same_user(sock), uid == os.getuid())
        with tempfile.TemporaryDirectory() as tmp:
            address = Path(tmp) / 'bridge.sock'
            address.write_text('retain')
            with self.assertRaises(PermissionError):
                ipc.PrivateServer(address, bridge.Handler)
            self.assertEqual(address.read_text(), 'retain')
