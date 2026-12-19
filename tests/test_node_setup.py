"""First login uses synthetic Tailscale status and a fake Docker process."""
from contextlib import ExitStack, redirect_stdout
import getpass
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import access
from lib import config, node_setup


class NodeSetupTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for module in (config, access, node_setup):
            stack.enter_context(patch.object(module, 'ROOT', self.root))
        self.path = self.root / '.env'
        self.env = b'# Keep this comment\r\nCOMPOSE_PROJECT_NAME=sample\r\nTS_AUTHKEY=\r\nAPP_KEY=unchanged'
        config.atomic_write(self.path, self.env)
        self.key = 'tskey-' + 'auth-fixture'
        self.cid = 'a' * 64
        self.fresh = dict(BackendState='NeedsLogin', Self=None)
        self.joined = dict(BackendState='Running', Self=dict(ID='node-1', DNSName='pi.example.ts.net.'))
        self.state = self.fresh
        self.profiles = []
        self.confirm = Mock(return_value=True)
        self.messages = stack.enter_context(redirect_stdout(io.StringIO()))
        self.tty = stack.enter_context(patch.object(sys.stdin, 'isatty', return_value=True))
        self.prompt = stack.enter_context(patch.object(getpass, 'getpass', return_value=self.key))
        self.container = stack.enter_context(patch.object(access, 'ts_container', return_value=self.cid))
        stack.enter_context(patch.dict(os.environ, {'DOCKER_HOST': 'unix:///var/run/docker.sock'}, clear=True))
        self.runner = stack.enter_context(patch.object(subprocess, 'run', side_effect=self.cli))
        self.sent = 0
        self.returncode = 0
        self.stdin_probe = 0

    def cli(self, cmd, **kw):
        self.assertNotIn(self.key, str(cmd))
        self.assertNotIn(self.key, str(kw['env']))
        self.assertEqual(cmd[:3], ['docker', '--host', 'unix:///var/run/docker.sock'])
        args = cmd[3:]
        if args == ['exec', self.cid, 'tailscale', 'status', '--json']:
            response = self.state
        elif args == ['exec', self.cid, 'tailscale', 'switch', '--list', '--json']:
            response = self.profiles
        elif args == ['exec', '-i', self.cid, 'cat', '/dev/stdin']:
            self.assertEqual(kw['input'], b'probe')
            return subprocess.CompletedProcess(cmd, self.stdin_probe, None, None)
        else:
            self.assertEqual(args, ['exec', '-i', self.cid, 'tailscale', 'up', '--auth-key=file:/dev/stdin',
                                    '--accept-dns=false', '--timeout=30s'])
            self.assertEqual(kw['input'], self.key.encode())
            self.assertEqual(kw['stdout'], subprocess.DEVNULL)
            self.assertEqual(kw['stderr'], subprocess.DEVNULL)
            self.assertFalse(kw['text'])
            self.sent += 1
            self.state = self.joined
            return subprocess.CompletedProcess(cmd, self.returncode, None, None)
        self.assertIsNone(kw['input'])
        return subprocess.CompletedProcess(cmd, 0, json.dumps(response))

    def test_fresh_login_uses_only_stdin_then_preserves_identity_on_resume(self):
        node_setup.ensure_node(self.confirm)
        after = self.path.read_bytes()
        self.assertEqual(after, self.env + b'\nTAILNET_HOSTNAME=pi.example.ts.net\n')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        node_setup.ensure_node(self.confirm)
        self.assertEqual(self.path.read_bytes(), after)
        self.assertEqual(self.sent, 1)
        self.assertEqual(self.confirm.call_count, 2)
        self.prompt.assert_called_once()
        self.assertNotIn(self.key, self.messages.getvalue())
        self.assertNotIn(self.key, str(self.confirm.mock_calls))
        for path in self.root.rglob('*'):
            if path.is_file():
                self.assertNotIn(self.key.encode(), path.read_bytes())

    def test_enrolled_node_only_offers_to_save_the_verified_name(self):
        self.state = self.joined
        with self.assertRaises(config.ConfigError):
            node_setup.ensure_node(lambda _: False)
        self.assertEqual(self.path.read_bytes(), self.env)
        node_setup.ensure_node(self.confirm)
        self.assertIn('pi.example.ts.net', self.confirm.call_args.args[0])
        self.prompt.assert_not_called()

    def test_previous_profile_or_unconfirmed_status_never_prompts_for_a_key(self):
        for self.state in ({}, dict(self.fresh, Self=[]), {'BackendState': 'NeedsMachineAuth'}, {'BackendState': 'NoState'},
                           {'BackendState': 'Stopped'}, dict(self.fresh, CurrentTailnet={'Name': 'old'}),
                           dict(self.fresh, Self=self.joined['Self']),
                           dict(self.joined, Self={'DNSName': 'bad\nname.ts.net'}),
                           dict(self.joined, Self={'DNSName': 'bad..name.ts.net'})):
            with self.subTest(state=self.state), self.assertRaises(config.ConfigError):
                node_setup.ensure_node(self.confirm)
        self.state = self.fresh
        self.profiles = [{'id': 'old'}]
        with self.assertRaises(config.ConfigError):
            node_setup.ensure_node(self.confirm)
        self.profiles = []
        config.atomic_write(self.root / 'local/access-enrollment.json', '{"services":["uptime-kuma"]}')
        with self.assertRaises(config.ConfigError):
            node_setup.ensure_node(self.confirm)
        self.confirm.assert_not_called()
        self.prompt.assert_not_called()
        self.assertEqual(self.path.read_bytes(), self.env)

    def test_never_changes_a_saved_name(self):
        existing = self.env + b'\nTAILNET_HOSTNAME=other.example.ts.net'
        config.atomic_write(self.path, existing)
        for self.state in (self.joined, self.fresh):
            with self.assertRaises(config.ConfigError):
                node_setup.ensure_node(self.confirm)
        self.assertEqual(self.path.read_bytes(), existing)
        self.confirm.assert_not_called()
        self.prompt.assert_not_called()

    def test_declined_and_unprotected_input_stop_before_login(self):
        with self.assertRaises(config.ConfigError):
            node_setup.ensure_node(lambda _: False)
        self.tty.return_value = False
        with self.assertRaises(config.ConfigError):
            node_setup.ensure_node(self.confirm)
        self.prompt.assert_not_called()
        self.tty.return_value = True
        self.prompt.side_effect = lambda _: warnings.warn('echo', getpass.GetPassWarning)
        with self.assertRaises(config.ConfigError):
            node_setup.ensure_node(self.confirm)
        self.prompt.side_effect = None
        self.prompt.return_value = 'wrong-key-kind'
        with self.assertRaises(config.ConfigError):
            node_setup.ensure_node(self.confirm)
        self.assertEqual(self.sent, 0)
        self.assertEqual(self.path.read_bytes(), self.env)

    def test_failed_login_is_not_repeated_or_logged(self):
        self.returncode = 1
        with self.assertRaisesRegex(config.ConfigError, 'unconfirmed') as raised:
            node_setup.ensure_node(self.confirm)
        self.assertEqual(self.sent, 1)
        self.assertNotIn(self.key, str(raised.exception) + self.messages.getvalue())
        self.assertEqual(self.path.read_bytes(), self.env)

    def test_unreadable_stdin_offers_manual_sign_in_without_requesting_key(self):
        self.stdin_probe = 1
        with self.assertRaisesRegex(config.ConfigError, 'private sign-in'):
            node_setup.ensure_node(self.confirm)
        self.prompt.assert_not_called()
        self.assertEqual(self.sent, 0)
        self.assertEqual(self.path.read_bytes(), self.env)

    def test_recheck_before_submitting_or_saving(self):
        def login_elsewhere(_):
            self.state = self.joined
            return self.key
        self.prompt.side_effect = login_elsewhere
        with self.assertRaises(config.ConfigError):
            node_setup.ensure_node(self.confirm)
        self.assertEqual(self.sent, 0)
        self.assertEqual(self.path.read_bytes(), self.env)

        def changed(_):
            config.atomic_write(self.path, self.env + b'\nNEW=1')
            return True
        with self.assertRaises(config.ConfigError):
            node_setup.ensure_node(changed)
        self.assertEqual(self.path.read_bytes(), self.env + b'\nNEW=1')

    def test_reject_remote_socket_for_private_stdin(self):
        with patch.dict(os.environ, DOCKER_HOST='tcp://invalid:2375'), self.assertRaises(config.ConfigError):
            config.docker_private_stdin('exec', '-i', self.cid, 'tailscale', 'up', data=b'fixture')
        self.runner.assert_not_called()
