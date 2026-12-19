"""Run the real owner API against a disposable local model socket, with no DNS."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from module_fixture import ComposeFixture, config, modules, service_config
from test_anime_server import AnimeServerFixture, server


QUESTION = {'messages': [{'role': 'user', 'content': 'Fixture private question'}]}


class ChatTests(AnimeServerFixture):
    def setUp(self):
        super().setUp()
        self.headers = {'Content-Type': 'application/json', 'X-Home-Pi': self.http.nonce}
        self.socket_path = str(Path(self.socket).parent / 'model.sock')
        sock = patch.object(server.chat, 'SOCKET', self.socket_path)
        sock.start()
        self.addCleanup(sock.stop)
        self.received = []

    @contextmanager
    def model(self, response, status=200):
        received = self.received

        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200 if self.path == '/health' else 404)
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')

            def do_POST(self):
                received.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                self.send_response(status)
                self.send_header('Content-Length', str(len(response)))
                self.end_headers()
                self.wfile.write(response)

        with server.ipc.PrivateServer(self.socket_path, Endpoint) as srv:
            worker = Thread(target=srv.serve_forever, args=(0.01,), daemon=True)
            worker.start()
            try:
                yield
            finally:
                srv.shutdown()
                worker.join(1)

    def test_missing_and_busy_offline_never_contact_a_remote_provider(self):
        with patch('socket.getaddrinfo', side_effect=AssertionError):
            self.assertFalse(self.request('/chat')[1]['available'])
            self.assertEqual(self.request('/chat', QUESTION, self.headers), (409, {'error': server.chat.UNAVAILABLE}))
            with self.http.chat.slot:
                self.assertIn('another', self.request('/chat', QUESTION, self.headers)[1]['error'])
            self.assertEqual(self.request('/chat?model=other')[0], 404)
            self.assertFalse(self.app.path.exists())
            self.add.assert_not_called()

    def test_only_bounded_plain_text_and_fixed_options_reach_the_model(self):
        reply = {'choices': [{'message': {'content': '<b>plain</b>'}, 'finish_reason': 'length'}]}
        with self.model(json.dumps(reply).encode()), patch('socket.getaddrinfo', side_effect=AssertionError):
            self.assertTrue(self.request('/chat')[1]['available'])
            self.assertEqual(self.request('/chat', QUESTION, self.headers),
                             (200, {'answer': '<b>plain</b>', 'truncated': True}))
        (endpoint, headers, body), = self.received
        self.assertFalse(self.request('/chat')[1]['available'])  # Stale socket after a stop.
        self.assertEqual(endpoint, '/v1/chat/completions')
        self.assertFalse({'Authorization', 'X-Home-Pi', 'Cookie'}.intersection(headers))
        self.assertEqual(body['messages'][0], {'role': 'system', 'content': server.chat.INSTRUCTION})
        self.assertEqual(body['messages'][1:], QUESTION['messages'])
        self.assertEqual(set(body), {'model', 'messages', 'max_tokens', 'temperature', 'stream', 'cache_prompt'})
        self.assertFalse(body['stream'] or body['cache_prompt'])
        self.assertEqual(body['max_tokens'], 256)
        self.assertEqual(body['model'], 'home-pi')
        for route in ('/chat', '/api', '/status', '/books', '/personal/read', '/personal/home'):
            self.assertNotIn('Fixture private', str(self.request(route)))
        self.assertFalse(any(p.is_file() for p in Path(self.socket).parent.iterdir()))

    def test_trust_boundary_rejects_invalid_or_cross_origin_requests(self):
        with patch.object(server.chat.ipc, 'connect', wraps=server.ipc.connect) as connect:
            for headers in ({}, {'Sec-Fetch-Site': 'cross-site', **self.headers}, {'Sec-Fetch-Site': 'same-site', **self.headers},
                            {**self.headers, 'Content-Type': 'text/plain'}, {**self.headers, 'X-Home-Pi': 'other'}):
                self.assertEqual(self.request('/chat', QUESTION, headers)[0], 403)
            for values in (dict(QUESTION, tools=[]), dict(QUESTION, model='other'), dict(QUESTION, url='http://example.invalid'),
                           {}, {'messages': []}, {'messages': QUESTION['messages'] * 2}, {'messages': 'ask'},
                           {'messages': [{'role': 'system', 'content': 'Review'}]},
                           {'messages': [{'role': 'user', 'content': ['image']}]},
                           {'messages': [{'role': 'user', 'content': 'text', 'file': 'other'}]}):
                self.assertEqual(self.request('/chat', values, self.headers)[0], 400)
            self.assertEqual(self.request('/chat', {'messages': [{'role': 'user', 'content': 'x' * 1301}]}, self.headers)[0], 409)
            self.assertTrue(all(args[0][0] == self.socket for args in connect.call_args_list))

    def test_invalid_model_responses_never_expose_errors(self):
        for message, status in ((b'private error', 403), (b'x' * 32769, 200), (b'{}', 200), (b'invalid', 200)):
            with self.model(message, status):
                self.assertEqual(self.request('/chat', QUESTION, self.headers), (409, {'error': server.chat.UNAVAILABLE}))


class ChatModuleTests(ComposeFixture):
    module = 'chat'

    def test_model_has_no_network_or_owner_state_and_requires_explicit_selection(self):
        spec = self.service
        self.assertEqual(spec['network_mode'], 'none')
        self.assertEqual(self.metadata['access'], [])
        self.assertEqual(self.metadata['requires'], ['anime'])
        self.assertNotIn('chat', modules.resolve(['anime']))
        self.assertEqual(modules.resolve(['chat']), ['media', 'anime', 'chat'])
        for key in ('ports', 'networks', 'secrets', 'devices', 'privileged', 'cap_add'):
            self.assertFalse(spec.get(key))
        self.assertTrue(spec['read_only'])
        self.assertEqual(spec['cap_drop'], ['ALL'])
        self.assertEqual(spec['logging']['driver'], 'none')
        self.assertEqual(spec['environment']['LLAMA_ARG_HOST'], '/run/chat/llama.sock')
        self.assertEqual(spec['user'], self.env['PUID'] + ':' + self.env['PGID'])
        self.assertTrue({'--offline', '--no-ui', '--no-slots', '--no-cache-prompt', '--log-disable'} <= set(spec['command']))
        self.assertNotIn('--tools', spec['command'])
        mounts = {m['target']: m for m in spec['volumes']}
        self.assertEqual(set(mounts), {'/models/model.gguf', '/run/chat'})
        self.assertTrue(mounts['/models/model.gguf']['read_only'])
        self.assertEqual(mounts['/run/chat']['source'], str(self.root / 'local/anime-web/chat'))
        with patch.object(service_config, 'ROOT', self.root), patch('lib.chat_model.verify', side_effect=config.ConfigError('invalid')) as verify:
            with self.assertRaisesRegex(config.ConfigError, 'invalid'):
                service_config.prepare_bind_directories(self.model, self.env)
            verify.assert_called_once_with(self.root)
            self.assertFalse((self.root / 'local/anime-web/chat').exists())
