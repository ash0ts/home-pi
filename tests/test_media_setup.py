"""Exercise initial media configuration only in an isolated dummy checkout."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import base64
import getpass
import importlib.util
from io import StringIO
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import warnings

DIRECTORY = Path(__file__).resolve().parents[1] / 'modules/media'
spec = importlib.util.spec_from_file_location('media_setup', DIRECTORY / 'setup.py')
media = importlib.util.module_from_spec(spec)
spec.loader.exec_module(media)
from lib import config
import service_config


class MediaSetupTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='media setup '))).resolve()
        for module in (media, config, service_config):
            stack.enter_context(patch.object(module, 'ROOT', self.root))
        self.path = self.root / '.env'
        self.raw = (f'COMPOSE_PROJECT_NAME=fixture\r\nPUID={os.getuid()}\r\nPGID={os.getgid()}\r\n'
                    "CUSTOM='$(do-not-execute)'").encode()
        config.atomic_write(self.path, self.raw)
        self.inputs = [base64.b64encode(b'm' * 32).decode(), '10.64.0.12/32',
                       'private owner fixture', 'private owner fixture', 'private player fixture', 'private player fixture']
        self.tty = stack.enter_context(patch.object(media.sys.stdin, 'isatty', return_value=True))
        self.prompt = stack.enter_context(patch.object(getpass, 'getpass', side_effect=self.inputs))
        self.openssl = stack.enter_context(patch.object(subprocess, 'run', side_effect=[
            SimpleNamespace(stdout=b'$6$fixture$' + c * 86 + b'\n') for c in (b'A', b'B')]))
        self.output = StringIO()
        stack.enter_context(redirect_stdout(self.output))
        stack.enter_context(redirect_stderr(self.output))

    def assert_clean(self):
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertFalse(list((self.root / 'local').glob('*')))
        for value in self.inputs:
            self.assertNotIn(value, self.output.getvalue())

    def test_rotation_changes_only_the_requested_login_and_requires_fresh_password(self):
        self.assertEqual(media.main([]), 0)
        paths = {role: self.root / 'local' / f'media-{role}.htpasswd' for role in ('owner', 'player')}
        originals = {role: path.read_bytes() for role, path in paths.items()}
        settings = self.path.read_bytes()
        key = (self.root / 'local/media-wireguard.key').read_bytes()
        args = ['--rotate-password', 'owner']
        self.prompt.reset_mock()
        with patch.object(media, 'command_lock') as lock:
            self.assertEqual(media.main([*args, '--dry-run']), 0)
            lock.assert_not_called()
        self.prompt.assert_not_called()
        new = 'new synthetic login'
        self.prompt.side_effect = [new] * 8
        with patch.object(media, 'password_hash') as encode:
            different = b'$6$fixture$' + b'C' * 86
            for index, role in enumerate(paths):
                encode.reset_mock()
                encode.side_effect = [different] * index + [originals[role].split(b':')[1].strip()]
                self.assertEqual(media.main(args), 1)
                self.assertEqual(encode.call_count, index + 1)
                self.assertEqual(paths['owner'].read_bytes(), originals['owner'])
            encode.side_effect = [different, different, b'invalid']
            self.assertEqual(media.main(args), 1)
            self.assertEqual(paths['owner'].read_bytes(), originals['owner'])
            encode.side_effect = [different] * 3
            self.assertEqual(media.main(args), 0)
            self.assertEqual(paths['owner'].read_bytes(), b'owner:' + different + b'\n')
        self.assertEqual(paths['owner'].stat().st_mode & 0o777, 0o600)
        self.assertEqual(paths['player'].read_bytes(), originals['player'])
        self.assertEqual(self.path.read_bytes(), settings)
        self.assertEqual((self.root / 'local/media-wireguard.key').read_bytes(), key)
        self.assertNotIn(new, self.output.getvalue())

    def test_permission_drift_blocks_operational_reads_and_links_block_repair(self):
        self.path.chmod(0o644)
        with self.assertRaisesRegex(config.ConfigError, '0600'):
            config.load_env()
        self.assertEqual(config.load_env(repair_permissions=True)['COMPOSE_PROJECT_NAME'], 'fixture')
        self.path.chmod(0o600)
        os.link(self.path, self.root / 'duplicate')
        with self.assertRaises(config.ConfigError):
            config.load_env(repair_permissions=True)
        (self.root / 'duplicate').unlink()
        with patch.object(os, 'geteuid', return_value=os.getuid() + 1), self.assertRaises(config.ConfigError):
            config.load_env()
        self.assert_clean()

    def test_success_private_credentials_preserve_existing_bytes_and_refuse_repeat(self):
        self.assertEqual(media.main([]), 0)
        self.assertTrue(self.path.read_bytes().startswith(self.raw + b'\n'))
        env = config.load_env()
        example = config.load_env(DIRECTORY / '.env.example')
        self.assertEqual({k: v for k, v in env.items() if k.startswith('MEDIA_')},
                         {**example, 'MEDIA_WIREGUARD_ADDRESSES': self.inputs[1]})
        files = {name: self.root / env[key] for name, (key, _) in media.FILES.items()}
        service_config.validate_media_secrets(env, files)
        self.assertEqual(files['media_wireguard_private_key'].read_text().strip(), self.inputs[0])
        original = {p: p.read_bytes() for p in [self.path, *files.values()]}
        self.assertEqual(media.main([]), 1)
        for p, data in original.items():
            self.assertEqual(p.read_bytes(), data)
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.openssl.call_count, 2)
        for call, value in zip(self.openssl.call_args_list, self.inputs[2::2]):
            self.assertEqual(call.args[0], ['openssl', 'passwd', '-6', '-stdin'])
            self.assertEqual(call.kwargs['input'], value.encode() + b'\n')
            self.assertEqual(set(call.kwargs['env']), {'PATH'})
            self.assertTrue(call.kwargs['capture_output'])
        for value in self.inputs:
            self.assertNotIn(value, self.output.getvalue())
            if value != self.inputs[1]:
                self.assertNotIn(value.encode(), self.path.read_bytes())

    def test_root_and_dry_run_never_lock_prompt_or_execute(self):
        with patch.object(media, 'command_lock') as lock:
            with patch.object(os, 'geteuid', return_value=0):
                self.assertEqual(media.main([]), 1)
            self.tty.return_value = False
            self.assertEqual(media.main(['--dry-run']), 0)
            self.assertEqual(media.main([]), 1)
            lock.assert_not_called()
        self.prompt.assert_not_called()
        self.openssl.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assert_clean()

    def test_rejects_existing_files_symlinks_and_retained_media(self):
        local = self.root / 'local'
        local.symlink_to(self.root)
        self.assertEqual(media.main([]), 1)
        local.unlink()
        local.mkdir()
        credential = local / 'media-owner.htpasswd'
        credential.symlink_to(self.root / 'missing')
        self.assertEqual(media.main([]), 1)
        self.assertTrue(credential.is_symlink())
        credential.unlink()
        config.atomic_write(credential, b'preserve')
        self.assertEqual(media.main([]), 1)
        self.assertEqual(credential.read_bytes(), b'preserve')
        credential.unlink()
        marker = local / 'selection.json'
        config.atomic_write(marker, '{"modules":["media"]}')
        self.assertEqual(media.main([]), 1)
        marker.unlink()
        (self.root / 'torrserver/config').mkdir(parents=True)
        self.assertEqual(media.main([]), 1)
        self.prompt.assert_not_called()
        self.assert_clean()

    def test_private_input_cancelled_mismatched_weak_or_reused(self):
        for effect in [EOFError, KeyboardInterrupt, lambda _: warnings.warn('unsafe', getpass.GetPassWarning),
                       [*self.inputs[:2], 'weak'], [*self.inputs[:3], 'different'], self.inputs[:4] + self.inputs[2:4]]:
            self.prompt.side_effect = effect
            self.assertEqual(media.main([]), 1)
            self.assert_clean()
        self.openssl.assert_not_called()

    def test_previous_playback_route_blocks_fresh_setup(self):
        with patch.object(media, 'owned_routes', return_value=[{'service': 'torrserver'}]):
            self.assertEqual(media.main([]), 1)
        self.prompt.assert_not_called()
        self.assert_clean()

    def test_hash_failure_or_invalid_input_never_installs_credentials(self):
        self.openssl.side_effect = subprocess.CalledProcessError(1, 'secret-command', stderr=b'private owner fixture')
        self.assertEqual(media.main([]), 1)
        self.assert_clean()
        self.openssl.side_effect = None
        self.openssl.return_value = SimpleNamespace(stdout=b'invalid-hash')
        self.prompt.side_effect = self.inputs
        self.assertEqual(media.main([]), 1)
        self.assert_clean()

    def test_setup_refuses_the_existing_active_browser_key(self):
        local = self.root / 'local'
        config.atomic_write(local / 'selection.json', '{"modules":["browser"]}')
        config.atomic_write(local / 'browser-key', self.inputs[0])
        original = self.raw + b'\nGLUETUN_WIREGUARD_KEY_FILE=./local/browser-key\nWIREGUARD_ADDRESSES=10.64.0.4/32'
        config.atomic_write(self.path, original)
        self.assertEqual(media.main([]), 1)
        self.assertIn('own Mullvad device', self.output.getvalue())
        self.assertNotIn(self.inputs[0], self.output.getvalue())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual({p.name for p in local.iterdir()}, {'selection.json', 'browser-key'})

    def test_interrupted_publication_rolls_back_only_new_files(self):
        def fail_env(path, data):
            if path == self.path:
                self.assertEqual(len(list((self.root / 'local').glob('media-*'))), 3)
                raise OSError('private owner fixture')
            config.atomic_write(path, data)

        with patch.object(media, 'atomic_write', side_effect=fail_env):
            self.assertEqual(media.main([]), 1)
        self.assert_clean()

    def test_new_credential_appearing_during_setup_is_preserved(self):
        link = os.link
        def concurrent_file(source, target):
            if target.name == 'media-player.htpasswd':
                config.atomic_write(target, 'keep')
            link(source, target)

        with patch.object(media.os, 'link', side_effect=concurrent_file):
            self.assertEqual(media.main([]), 1)
        self.assertEqual(self.path.read_bytes(), self.raw)
        retained, = (self.root / 'local').iterdir()
        self.assertEqual(retained.read_text(), 'keep')

    def test_rejects_invalid_project_identity_permissions_and_env_symlink(self):
        self.path.chmod(0o644)
        self.assertEqual(media.main([]), 1)
        for invalid in (b'PUID=1000\nPGID=1000\n', self.raw + b'\nMEDIA_WIREGUARD_KEY_FILE=existing',
                        self.raw.replace(f'PUID={os.getuid()}'.encode(), b'PUID=0')):
            config.atomic_write(self.path, invalid)
            self.assertEqual(media.main([]), 1)
            self.assertEqual(self.path.read_bytes(), invalid)
        self.path.unlink()
        self.path.symlink_to(self.root / 'existing')
        self.assertEqual(media.main([]), 1)
        self.assertTrue(self.path.is_symlink())
        self.prompt.assert_not_called()


if __name__ == '__main__':
    unittest.main()
