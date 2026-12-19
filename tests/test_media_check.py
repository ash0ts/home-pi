"""Exercise the guided login checks with a disposable model and in-memory HTTP sockets."""
import base64
from contextlib import ExitStack, redirect_stdout, redirect_stderr
import getpass
import http.client
from io import BytesIO, StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from lib import config, media_check as check

PASSWORDS = {'owner': 'fixture-owner:secret', 'player': 'fixture player secret'}
MEDIA = ['media-gateway', 'media-vpn', 'torrserver']
LIBRARY = ['anime', 'anime-bridge', 'anime-gateway']


class Socket:
    """Use the standard library's actual header generation and parsing without TCP."""
    def __init__(self, test, port):
        self.test = test
        self.port = port
        self.sent = None

    def sendall(self, data):
        self.sent = data

    def makefile(self, mode):
        request = self.sent.decode('ascii')
        method, path, _ = request.split('\r\n')[0].split()
        if 'Authorization: Basic ' not in request:
            realm = 'Kodi playback' if self.port == 8091 else 'Media owner'
            reply = self.test.challenge or f'401 Unauthorized\r\nWWW-Authenticate: Basic realm="{realm}"'
        else:
            auth = request.split('Authorization: Basic ')[1].split('\r\n')[0]
            role, _, password = base64.b64decode(auth).decode('ascii').partition(':')
            self.test.assertEqual(PASSWORDS[role], password)
            query = self.port, method, path, role
            self.test.probes.append(query)
            if method == 'PROPFIND':
                self.test.assertIn('Depth: 1\r\n', request)
            status = self.test.results.get(query)
            if status is None:
                self.test.fail(f'Unexpected probe {query}')
            reply = f'{status} Status'
        return BytesIO(f'HTTP/1.1 {reply}\r\nContent-Length: 0\r\n\r\n'.encode())

    def close(self):
        pass


class GuidedLoginTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(config, 'ROOT', self.root))
        stack.enter_context(patch.object(config, '_run_docker', side_effect=AssertionError('Live Docker call')))
        stack.enter_context(patch.object(check, 'reject_root'))
        self.out = StringIO()
        stack.enter_context(redirect_stdout(self.out))
        stack.enter_context(redirect_stderr(self.out))
        self.tty = stack.enter_context(patch.object(sys.stdin, 'isatty', return_value=True))
        self.prompt = stack.enter_context(patch.object(getpass, 'getpass', side_effect=list(PASSWORDS.values())))
        services = {s: {'image': s + '@sha256:' + 'f' * 64} for s in MEDIA + LIBRARY}
        self.model = {'services': services}
        def port(src, dst):
            return {'published': str(src), 'target': dst, 'host_ip': '127.0.0.1'}
        services['media-vpn']['ports'] = [port(8090, 8080), port(8091, 8082)]
        for role, target in [('media-gateway', 8080), ('torrserver', 8082)]:
            services[role].update(network_mode='service:media-vpn', labels={check.modules.SERVE_TARGET: str(target)})
        services['anime-gateway']['ports'] = [port(8092, 8083)]
        stack.enter_context(patch.object(check.update, 'selected_model', return_value=self.model))
        stack.enter_context(patch.object(check, 'load_env', return_value={'COMPOSE_PROJECT_NAME': 'fixture'}))
        stack.enter_context(patch.object(check.backup, 'state_policy', return_value={}))
        self.records = [{'service': name, 'was_running': True, 'image_reference': spec['image']}
                        for name, spec in services.items()]
        self.inventory = stack.enter_context(patch.object(check.backup, 'inventory', return_value=self.records))
        self.prior = stack.enter_context(patch.object(check.update, 'prior_revisions'))
        self.runtime = stack.enter_context(patch.object(check.doctor, 'collect',
                                                         return_value=[check.doctor.check('gateway', 'PASS', 'fixture')]))
        self.probes, self.challenge = [], None
        self.results = {
            (8090, 'GET', '/', 'owner'): 200, (8090, 'GET', '/', 'player'): 401,
            (8091, 'PROPFIND', '/dav/', 'player'): 207, (8091, 'PROPFIND', '/dav/', 'owner'): 401,
            (8091, 'GET', '/', 'player'): 404, (8090, 'PROPFIND', '/dav/', 'player'): 404,
            (8090, 'GET', '/anime', 'owner'): 404, (8090, 'GET', '/anime/', 'owner'): 404,
            (8092, 'GET', '/', 'owner'): 200, (8092, 'GET', '/', 'player'): 401,
        }

        def connect(conn):
            self.assertEqual(conn.host, '127.0.0.1')
            self.assertIn(conn.port, (8090, 8091, 8092))
            self.assertLessEqual(conn.timeout, 5)
            conn.sock = Socket(self, conn.port)
        self.connect = stack.enter_context(patch.object(http.client.HTTPConnection, 'connect', autospec=True, side_effect=connect))

    def test_media_uses_only_owner_queue_and_playback(self):
        check.verify_logins()
        self.assertEqual(self.prompt.call_count, 2)
        self.assertEqual(self.runtime.call_args.args[2], MEDIA)
        self.assertCountEqual(self.probes, [q for q in self.results if q[0] != 8092])
        self.assertEqual(self.out.getvalue(), '')

    def test_library_checks_both_working_credentials(self):
        check.verify_logins(library=True)
        self.assertEqual(self.runtime.call_args.args[2], LIBRARY + MEDIA)
        self.assertCountEqual(self.probes, self.results)
        self.assertEqual(self.prompt.call_count, 2)

    def test_block_failed_runtime_and_stale_credentials(self):
        self.runtime.return_value = [check.doctor.check('secrets.media-gateway', 'FAIL', 'fixture')]
        with self.assertRaises(config.ConfigError):
            check.verify_logins()
        self.connect.assert_not_called()

    def test_unresolved_deployment_stops_before_http(self):
        self.prior.side_effect = config.ConfigError('Unresolved deployment')
        with self.assertRaisesRegex(config.ConfigError, 'Unresolved deployment'):
            check.verify_logins()
        self.connect.assert_not_called()

    def test_changed_port_stops_before_http(self):
        self.model['services']['media-vpn']['ports'][1]['published'] = '13001'
        with self.assertRaises(config.ConfigError):
            check.verify_logins()
        self.connect.assert_not_called()

    def test_wrong_image_stops_before_http(self):
        self.records[0]['image_reference'] = 'wrong'
        with self.assertRaises(config.ConfigError):
            check.verify_logins()
        self.connect.assert_not_called()

    def test_do_not_send_credentials_after_missing_or_interrupted_challenge(self):
        for reply in ('200 OK', '302 Found\r\nLocation: https://fixture.invalid',
                      '401 Unauthorized\r\nWWW-Authenticate: Basic realm="Unknown"',
                      '401 Unauthorized\r\nWWW-Authenticate: Basic realm="Media owner"\r\nConnection: close'):
            self.prompt.side_effect = list(PASSWORDS.values())
            self.challenge = reply
            with self.subTest(reply=reply), self.assertRaises(config.ConfigError):
                check.verify_logins()
        self.assertFalse(self.probes)

    def test_deny_wrong_login_or_route_even_after_success(self):
        for query in self.results:
            self.prompt.side_effect = list(PASSWORDS.values())
            with self.subTest(query=query), patch.dict(self.results, {query: 302}), self.assertRaises(config.ConfigError):
                check.verify_logins(library=True)

    def test_interrupted_request_does_not_show_cause_or_send_again(self):
        self.connect.side_effect = http.client.BadStatusLine(PASSWORDS['owner'])
        with self.assertRaises(config.ConfigError) as error:
            check.verify_logins()
        self.assertEqual(self.connect.call_count, 1)
        self.assertNotIn(PASSWORDS['owner'], str(error.exception) + self.out.getvalue())

    def test_no_password_prompt_when_piped(self):
        self.tty.return_value = False
        with self.assertRaises(config.ConfigError):
            check.verify_logins()
        self.prompt.assert_not_called()
        self.connect.assert_not_called()

    def test_interrupted_or_echoing_prompts_stop_before_connections(self):
        def fallback(*args):
            warnings.warn('unsafe', getpass.GetPassWarning)
            self.fail('Echo fallback was allowed')
        for prompt in (fallback, [PASSWORDS['owner'], EOFError()], [PASSWORDS['owner']] * 2):
            self.prompt.side_effect = prompt
            with self.assertRaises(config.ConfigError):
                check.verify_logins()
        self.connect.assert_not_called()
        self.assertFalse((self.root / '.context').exists())
        self.assertEqual(self.out.getvalue(), '')
