"""The standalone Pi check only sees a synthetic filesystem and fixed labels."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from lib import prior_install as probe


class PreviousInstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = '/home/fixture-user'
        self.owner = self.root / self.home[1:]
        self.owner.mkdir(parents=True)

    def marker(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('private-fixture-value')
        return path

    def run_probe(self, *args):
        # Exercise the actual stdin-independent Python source sent over SSH.
        source = Path(probe.__file__).read_text()
        stdout, stderr = io.StringIO(), io.StringIO()
        account = SimpleNamespace(pw_dir=self.home)
        real_open = os.open

        def directory_only(path, flags, **kwargs):
            self.assertEqual(flags, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
            if path == '/':
                return real_open(self.root, flags)
            self.assertIn('dir_fd', kwargs)
            self.assertNotIn('/', path)
            return real_open(path, flags, **kwargs)

        before = {path: path.lstat().st_mtime_ns for path in self.root.rglob('*')}
        with patch.object(sys, 'argv', ['-c', *args]), patch.object(sys, 'platform', 'linux'), \
                patch.object(os, 'open', side_effect=directory_only), \
                patch.object(probe.pwd, 'getpwuid', return_value=account), \
                patch.object(os, 'uname', return_value=SimpleNamespace(machine='aarch64')), \
                patch('builtins.open', side_effect=AssertionError('opened a file')), \
                patch.object(io, 'open', side_effect=AssertionError('opened a file')), \
                patch.object(os, 'listdir', side_effect=AssertionError('listed a directory')), \
                patch.object(os, 'scandir', side_effect=AssertionError('scanned a directory')), \
                redirect_stdout(stdout), redirect_stderr(stderr), self.assertRaises(SystemExit) as exit_code:
            exec(compile(source, '<probe>', 'exec'), {'__name__': '__main__'})
        self.assertEqual(exit_code.exception.code, 0, stderr.getvalue())
        self.assertEqual(stderr.getvalue(), '')
        self.assertEqual(before, {path: path.lstat().st_mtime_ns for path in self.root.rglob('*')})
        for private in ('private-fixture-value', 'fixture-user', str(self.root)):
            self.assertNotIn(private, stdout.getvalue())
        return stdout.getvalue().encode()

    def test_december_2025_layout_and_original_app_data(self):
        for marker in ('docker-compose.yml', '.env', 'pihole/etc-pihole/setupVars.conf',
                       'tailscale/var-lib/tailscaled.state', 'uptime-kuma/data/kuma.db',
                       'speedtest-tracker/config/database.sqlite', 'webtop/config/settings',
                       'homer/assets/config.yml', 'local/wireguard-private-key'):
            self.marker(self.owner / 'home-pi' / marker)
        self.marker('etc/apt/sources.list.d/mullvad.list')
        self.marker('var/lib/docker/volumes/private-project/marker')
        raw = self.run_probe()
        self.assertTrue(probe.has_evidence(raw))
        self.assertEqual(set(json.loads(raw)['markers']), {
            'arm64', 'default', 'compose', 'settings', 'pihole', 'tailscale', 'identity', 'kuma', 'database',
            'speedtest', 'webtop', 'apps', 'vpn', 'docker', 'mullvad'})
        report = probe.describe(raw)
        self.assertEqual(self.run_probe('--summary').decode(), report + '\n')
        self.assertIn('original encryption key', report)
        self.assertIn('No login', report)
        self.assertNotIn('private-project', report)

    def test_operating_system_and_unrelated_files_do_not_imply_install_or_blank_card(self):
        for marker in ('etc/debian_version', 'etc/rpi-issue', 'boot/firmware/config.txt',
                       'etc/apt/sources.list.d/docker.sources', 'usr/bin/docker', self.owner / '.env',
                       self.owner / 'unrelated/home-pi/docker-compose.yaml'):
            self.marker(marker)
        raw = self.run_probe()
        self.assertFalse(probe.has_evidence(raw))
        self.assertEqual(set(json.loads(raw)['markers']), set(probe.SYSTEM))
        self.assertIn('Other users, paths and drives', probe.describe(raw))
        self.assertIn('Keep the original card intact', probe.describe(raw))

    def test_alternative_locations_and_host_state(self):
        for name in ('HomePi', 'home-pi-unknown', 'docker/home-pi', 'Documents/GitHub/home-pi',
                     'opt/home-pi', 'srv/home-pi', 'var/lib/tailscale', 'etc/mullvad-vpn', 'var/lib/containerd'):
            with self.subTest(location=name):
                base = self.root if name.startswith(('opt/', 'srv/', 'var/', 'etc/')) else self.owner
                place = base / name
                place.mkdir(parents=True)
                raw = self.run_probe()
                self.assertEqual(probe.has_evidence(raw), name != 'home-pi-unknown')
                place.rmdir()
        self.marker(self.owner / 'docker-compose.yaml')
        self.marker(self.owner / '.env')
        self.assertIn('settings', probe._decode(self.run_probe()))

    def test_unknown_entry_symlink_hardlink_and_missing_home_fail_closed(self):
        source = self.marker('other/uptime-kuma/data/kuma.db')
        checkout = self.owner / 'home-pi'
        checkout.symlink_to(self.root / 'other')
        flags = probe._decode(self.run_probe())
        self.assertEqual(flags, {'arm64', 'incomplete'})
        checkout.unlink()
        checkout.mkdir()
        (checkout / 'tailscale').symlink_to(self.root / 'other')
        os.link(source, checkout / '.env')
        os.mkfifo(checkout / 'docker-compose.yaml')
        self.assertEqual(probe._decode(self.run_probe()), {'arm64', 'default', 'incomplete'})
        self.owner.rename(self.owner.with_name('moved'))
        self.assertEqual(probe._decode(self.run_probe()), {'arm64', 'incomplete'})

    def test_permission_errors_are_reported_without_private_paths(self):
        real_open = os.open

        def blocked(name, *args, **kwargs):
            if name == 'etc':
                raise PermissionError('private-fixture-value')
            return real_open(name, *args, **kwargs)

        with patch.object(os, 'open', side_effect=blocked):
            flags = probe.inspect(self.root, self.home)
        raw = probe._encode(flags)
        self.assertTrue(probe.has_evidence(raw))
        self.assertIn('inaccessible', probe.describe(raw))
        self.assertNotIn('private-fixture-value', probe.describe(raw))

    def test_root_wrong_arguments_and_wrong_host_stop_before_inspecting(self):
        with patch.object(probe, 'inspect') as inspect, redirect_stderr(io.StringIO()):
            for args, uid, platform in (([], 0, 'linux'), (['--path'], 1, 'linux'), ([], 1, 'darwin')):
                with patch.object(os, 'geteuid', return_value=uid), patch.object(sys, 'platform', platform):
                    self.assertEqual(probe.main(args), 1)
            inspect.assert_not_called()

    def test_untrusted_reply_never_becomes_terminal_text(self):
        good = probe._encode({'compose'})
        for raw in (b'', None, good + b'private', b'\x1b[2J' + good, b'\xff',
                    b'{"schema_version":1,"markers":["compose","compose"]}',
                    b'{"schema_version":1,"markers":["private"],"markers":[]}',
                    b'{"schema_version":1,"markers":[{}]}', b'[' * 4097,
                    good.replace(b'compose', b'private'), good.replace(b'1', b'true')):
            for decode in (probe.has_evidence, probe.describe):
                with self.assertRaisesRegex(ValueError, 'Unrecognized') as error:
                    decode(raw)
                self.assertNotIn('private', str(error.exception))


if __name__ == '__main__':
    unittest.main()
