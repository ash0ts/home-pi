"""Exercise the HTTP contract on a private temporary Unix socket. All upstreams are fake."""
from contextlib import ExitStack
from http.client import HTTPResponse
import json
from pathlib import Path
import socket
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import Mock, patch

from test_anime_library import APP, FILE, NOW, SEND, SHOW, library

with patch.object(sys, 'path', [str(APP), *sys.path]):
    import server


class AnimeServerFixture(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.socket = str(root / 'owner.sock')
        if sys.platform == 'darwin' and not hasattr(socket.socket, 'getpeereid'):
            stack.enter_context(patch.object(server.ipc, 'same_user', return_value=True))
        stack.enter_context(patch.object(server.ipc, 'WEB', self.socket))
        self.now = stack.enter_context(patch.object(library, 'time', Mock(time=Mock(return_value=NOW)))).time
        stack.enter_context(patch.object(library, 'vpn_ready', return_value=True))
        stack.enter_context(patch.object(library.bridge, 'catalog', return_value=[SHOW]))
        stack.enter_context(patch.object(library.bridge, 'releases', return_value=[FILE]))
        self.add = stack.enter_context(patch.object(library.bridge, 'add'))
        self.listed = stack.enter_context(patch.object(library.bridge, 'listed', return_value=True))
        self.app = library.Library(root / 'owner.json')
        self.app.poll()
        self.http = stack.enter_context(server.Server(self.app, self.socket))
        self.http.worker = Mock(is_alive=Mock(return_value=True))
        worker = Thread(target=self.http.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        stack.callback(worker.join, 2)
        stack.callback(self.http.shutdown)

    def request(self, path, data=None, headers=None):
        method = 'GET' if data is None else 'POST'
        body = b'' if data is None else data if isinstance(data, bytes) else json.dumps(data).encode()
        fields = {'Content-Length': str(len(body)), **(headers or {})}
        lines = ''.join(f'{key}: {value}\r\n' for key, value in fields.items())
        with server.ipc.connect(self.socket, 2) as conn:
            # Denied requests may close immediately after headers. Submit the
            # whole small fixture in one write, including the rejected body.
            conn.sendall(f'{method} {path} HTTP/1.0\r\n{lines}\r\n'.encode() + body)
            with HTTPResponse(conn) as response:
                response.begin()
                self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                self.assertIn("frame-ancestors 'none'", response.getheader('Content-Security-Policy'))
                return response.status, json.loads(response.read())


class AnimeServerTests(AnimeServerFixture):
    def test_page_assets_can_arrive_together_before_first_accept(self):
        # Reproduce a cold reload while the owner is briefly busy. No request
        # handlers run until serve_forever, so the listen queue must fit the burst.
        with ExitStack() as stack:
            path = str(Path(self.socket).with_name('burst.sock'))
            stack.enter_context(server.Server(self.app, path))
            for asset in server.ASSETS:
                if asset != '/':
                    client = stack.enter_context(socket.socket(socket.AF_UNIX))
                    client.settimeout(1)
                    client.connect(path)

    def test_history_readback_only_checks_a_previous_send_and_cannot_replay_it(self):
        headers = {'Content-Type': 'application/json', 'X-Home-Pi': self.http.nonce}
        body = {'hash': SEND['hash']}
        self.assertEqual(self.request('/queue-check', body, headers)[0], 409)
        self.app.change(dict(action='follow', id=SHOW['id']))
        self.app.poll()
        self.app.change(SEND)
        before = self.app.path.read_bytes()
        self.assertEqual(self.request('/queue-check', body)[0], 403)
        self.assertEqual(self.request('/queue-check', body, dict(headers, **{'Sec-Fetch-Site': 'same-site'}))[0], 403)
        self.assertEqual(self.request('/queue-check', SEND, headers)[0], 409)
        self.assertEqual(self.request('/queue-check', {'hash': '2' * 40}, headers)[0], 409)
        with patch.object(library, 'vpn_ready', return_value=False):
            self.assertEqual(self.request('/queue-check', body, headers)[0], 409)
        self.listed.assert_not_called()
        self.listed.side_effect = [library.bridge.QueueError(), False, True]
        self.assertEqual(self.request('/queue-check', body, headers)[0], 409)
        for shown in (False, True):
            self.assertEqual(self.request('/queue-check', body, headers), (200, {'listed': shown}))
        self.assertEqual(self.app.path.read_bytes(), before)
        self.add.assert_called_once_with(SEND['hash'])

    def test_status_and_summary_do_not_fetch_the_library_or_rotate_the_nonce(self):
        code, snapshot = self.request('/api')
        self.assertEqual(code, 200)
        self.assertEqual(snapshot['nonce'], self.http.nonce)
        self.assertNotIn('description', snapshot['shows'][0])
        with patch.object(self.app, 'snapshot', side_effect=AssertionError):
            code, marker = self.request('/status')
            self.assertEqual(code, 200)
            self.assertEqual(marker['revision'], snapshot['revision'])
            self.assertLess(len(json.dumps(marker)), 512)
            self.assertNotIn('nonce', marker)
            self.assertEqual(self.request('/summary/45'), (200, {'description': SHOW['description']}))
            for path in ('/summary/46', '/summary/../owner.json', '/owner.json', '/../library.py'):
                self.assertEqual(self.request(path), (404, {}))
        self.assertEqual(self.request('/api')[1]['nonce'], snapshot['nonce'])

    def test_health_and_source_checks_have_separate_failure_modes(self):
        self.assertTrue(server.probe('/health'))
        self.assertTrue(server.probe('/status'))
        self.app.change(dict(action='follow', id=SHOW['id']))
        self.assertTrue(server.probe('/health'))
        self.assertFalse(server.probe('/status'))
        self.app.poll()
        self.assertTrue(server.probe('/status'))
        self.now.return_value += 241
        self.assertFalse(server.probe('/health'))
        self.assertFalse(self.request('/api')[1]['matches'][0]['eligible'])
        self.app.poll()
        self.http.worker.is_alive.return_value = False
        self.assertFalse(server.probe('/health'))

    def test_unfinished_first_poll_has_a_bounded_startup_grace(self):
        self.http.library = library.Library(self.app.path)
        self.assertTrue(server.probe('/health'))
        self.assertFalse(server.probe('/status'))
        self.http.started -= 211
        self.assertFalse(server.probe('/health'))

    def test_storage_error_returns_no_private_details_and_does_not_send(self):
        self.app.change(dict(action='follow', id=SHOW['id']))
        self.app.poll()
        headers = {'Content-Type': 'application/json', 'X-Home-Pi': self.http.nonce}
        with patch.object(library, '_commit', side_effect=OSError('sensitive details')):
            code, data = self.request('/api', SEND, headers)
        self.assertEqual(code, 503)
        self.assertNotIn('sensitive details', json.dumps(data))
        self.add.assert_not_called()
        self.assertIsNone(self.request('/api')[1]['pending'])

    def test_library_imports_require_same_origin_nonce_and_explicit_approval(self):
        valid = {'Content-Type': 'application/json', 'X-Home-Pi': self.http.nonce}
        save = dict(action='save_title', kind='movie', title='Test Reel', year=2000)
        self.assertEqual(self.request('/api', save, valid)[0], 200)
        link = 'magnet:?xt=urn:btih:' + '1' * 40 + '&dn=Test.Reel.2000&tr=private'
        payload = dict(action='import', magnets=link)
        for headers in ({}, {**valid, 'Sec-Fetch-Site': 'same-site'}, {**valid, 'X-Home-Pi': 'wrong'}):
            self.assertEqual(self.request('/api', payload, headers)[0], 403)
        code, body = self.request('/api', payload, valid)
        self.assertEqual(code, 200)
        self.assertNotIn('private', json.dumps(body))
        self.assertNotIn('magnet:', json.dumps(body))
        item, = body['imports']
        approved = dict(action='queue_screen', id=item['id'], hash=item['hash'], episode=0, season=0)
        self.assertEqual(self.request('/api', approved, {**valid, 'Sec-Fetch-Site': 'cross-site'})[0], 403)
        self.add.assert_not_called()
        self.assertEqual(self.request('/api', approved, valid)[0], 200)
        self.add.assert_called_once_with(item['hash'], category='movie')

    def test_release_feed_opt_in_and_send_each_require_owner_request(self):
        valid = {'Content-Type': 'application/json', 'X-Home-Pi': self.http.nonce}
        invalid = [{**valid, 'Sec-Fetch-Site': 'cross-site'}, {**valid, 'X-Home-Pi': 'wrong'}]
        save = dict(action='save_title', kind='movie', title='Test Reel', year=2000)
        self.assertEqual(self.request('/api', save, valid)[0], 200)
        enable = dict(action='auto_releases', enabled=True)
        for headers in invalid:
            self.assertEqual(self.request('/api', enable, headers)[0], 403)
        film = dict(title='Test Reel (2000) 1080p', name='Test Reel', year=2000, imdb='tt1234567',
                    hash='1' * 40, quality='1080p', size=10000, seeders=4, published=NOW - 20)
        with patch.object(library.bridge, 'latest', return_value=[film]) as read:
            self.app.poll()
            read.assert_not_called()
            self.assertEqual(self.request('/api', enable, valid)[0], 200)
            self.app.poll()
            read.assert_called_once_with('films')
        self.assertTrue(server.probe('/status'))
        item, = self.request('/api')[1]['suggestions']
        approve = dict(action='queue_auto', id=item['id'], hash=item['hash'], season=0, episode=0)
        for headers in invalid:
            self.assertEqual(self.request('/api', approve, headers)[0], 403)
        self.add.assert_not_called()
        self.assertEqual(self.request('/api', approve, valid)[0], 200)
        self.add.assert_called_once_with(item['hash'], category='movie')

    def test_only_nonce_authenticated_requests_can_submit_or_reconcile(self):
        nonce = self.request('/api')[1]['nonce']
        valid = {'Content-Type': 'application/json', 'X-Home-Pi': nonce}
        self.assertEqual(self.request('/api', dict(action='follow', id=SHOW['id']), valid)[0], 200)
        self.app.poll()
        for headers in ({}, {'Content-Type': 'application/json'}, {'X-Home-Pi': nonce},
                        {**valid, 'Sec-Fetch-Site': 'cross-site'}, {**valid, 'X-Home-Pi': 'expired'}):
            self.assertEqual(self.request('/api', SEND, headers)[0], 403)
        # The server rejects the declared size before reading any body.
        self.assertEqual(self.request('/api', b'', {**valid, 'Content-Length': '10000'})[0], 400)
        for payload in (b'[]', b'not json'):
            self.assertEqual(self.request('/api', payload, valid)[0], 400)
        self.add.assert_not_called()
        self.add.side_effect = library.bridge.QueueError()
        self.assertEqual(self.request('/api', SEND, valid)[0], 409)
        pending = self.request('/api')[1]['pending']
        check = dict(action='check', hash=FILE['hash'], decision=pending['decision'])
        self.assertEqual(self.request('/api', check)[0], 403)
        self.listed.assert_not_called()
        code, result = self.request('/api', check, valid)
        self.assertEqual(code, 200)
        self.assertIsNone(result['pending'])
        self.assertEqual(result['history'][0]['hash'], FILE['hash'])
        self.add.assert_called_once_with(FILE['hash'])
        self.listed.assert_called_once_with(FILE['hash'])
