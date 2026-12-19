"""The Docker bootstrap must never touch the test host's APT, network or daemon."""
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from lib import docker_install as installer
from lib.config import ConfigError
import setup


class DockerInstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='fake apt ')
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        apt = root / 'etc/apt'
        self.source = apt / 'sources.list.d/home-pi-docker.sources'
        self.source.parent.mkdir(parents=True)
        self.stage = self.source.parent / '.home-pi.12345678'
        self.release = root / 'etc/os-release'
        self.release.write_text('ID=debian\nVERSION_CODENAME="bookworm"\n')
        self.root = root / 'checkout'
        self.root.mkdir()

        # Remap the absolute Linux paths used for host detection into this fixture.
        def local_path(path):
            return Path(path) if Path(path).is_relative_to(root) else root / path.lstrip('/')

        self.addCleanup(patch.stopall)
        patch.multiple(installer, APT=apt, SOURCE=self.source, ROOT=self.root, Path=local_path).start()
        self.which = patch.object(installer.shutil, 'which', return_value=None).start()
        self.download = patch.object(installer.urllib.request, 'urlopen').start()
        self.run = patch.object(subprocess, 'run', side_effect=self.command).start()
        self.arch = 'arm64'
        self.key = b'-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nfixture\n-----END PGP PUBLIC KEY BLOCK-----\n'
        self.download.return_value = io.BytesIO(self.key)
        patch.object(installer, 'DEBIAN_SIGNING_SHA256', hashlib.sha256(self.key).hexdigest()).start()

    def command(self, argv, *, check, **kwargs):
        self.assertTrue(check)
        self.assertFalse(kwargs.get('shell'))
        if argv == ['dpkg', '--print-architecture']:
            return subprocess.CompletedProcess(argv, 0, self.arch + '\n')
        self.assertEqual(argv[0], 'sudo')
        return subprocess.CompletedProcess(argv, 0, str(self.stage) + '\n' if argv[1] == 'mktemp' else '')

    def test_first_install_pins_key_and_scopes_it_to_the_debian_source(self):
        installer.install()
        self.download.assert_called_once_with('https://download.docker.com/linux/debian/gpg', timeout=20)
        commands = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(commands[1:], [
            ['sudo', 'mktemp', str(self.source.parent / '.home-pi.XXXXXXXX')],
            ['sudo', 'tee', str(self.stage)],
            ['sudo', 'chmod', '0644', str(self.stage)],
            ['sudo', 'ln', '-T', str(self.stage), str(self.source)],
            ['sudo', 'unlink', str(self.stage)],
            ['sudo', 'apt-get', 'update', '--error-on=any'],
            ['sudo', 'apt-get', 'install', '--no-remove', '--no-upgrade', '-y', 'docker-ce', 'docker-ce-cli',
             'containerd.io', 'docker-buildx-plugin', 'docker-compose-plugin'],
        ])
        source = self.run.call_args_list[2].kwargs['input']
        self.assertEqual(source, b'Types: deb\nURIs: https://download.docker.com/linux/debian\n'
                         b'Suites: bookworm\nComponents: stable\nArchitectures: arm64\nSigned-By:\n'
                         b' -----BEGIN PGP PUBLIC KEY BLOCK-----\n .\n fixture\n -----END PGP PUBLIC KEY BLOCK-----\n')

    def test_changed_key_fails_before_any_sudo(self):
        self.download.return_value = io.BytesIO(self.key + b'\n')
        with self.assertRaisesRegex(ConfigError, 'signing key'):
            installer.install()
        self.assertEqual([call.args[0] for call in self.run.call_args_list], [['dpkg', '--print-architecture']])

    def test_unsupported_platforms_refused_before_download(self):
        for distribution, suite, arch in (('ubuntu', 'bookworm', 'arm64'), ('debian', 'bookworm', 'armhf'),
                                          ('debian', 'unknown', 'arm64')):
            with self.subTest(distribution=distribution, suite=suite, arch=arch):
                self.release.write_text(f'ID={distribution}\nVERSION_CODENAME={suite}\n')
                self.arch = arch
                with self.assertRaises(ConfigError):
                    installer.check_host()
        self.download.assert_not_called()
        self.assertTrue(all(call.args[0][0] == 'dpkg' for call in self.run.call_args_list))

    def test_preserve_existing_docker_and_configuration(self):
        self.which.return_value = '/usr/bin/docker'
        with self.assertRaises(ConfigError):
            installer.install()
        self.which.return_value = None
        for path in (self.root / '.env', self.root / 'local/current-deployment.json',
                     self.root.parent / 'var/lib/docker', self.root.parent / 'etc/docker'):
            with self.subTest(path=path):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                with self.assertRaises(ConfigError):
                    installer.install()
                path.unlink()
        self.run.assert_not_called()
        self.download.assert_not_called()

    def test_foreign_apt_source_preserved(self):
        other = self.source.with_name('vendor.list')
        other.write_text('deb https://download.docker.com/linux/debian bookworm stable\n')
        with self.assertRaisesRegex(ConfigError, 'already exists'):
            installer.install()
        self.download.assert_not_called()
        self.assertEqual(self.run.call_count, 1)

    def test_only_exact_root_owned_source_is_resumable(self):
        self.source.symlink_to('missing')
        with self.assertRaises(ConfigError):
            installer.publish_source(b'reviewed')
        self.source.unlink()
        self.source.write_bytes(b'reviewed')
        source = Mock(wraps=self.source)
        with patch.object(installer, 'SOURCE', source):
            for uid, mode, content in ((1000, 0o644, b'reviewed'), (0, 0o664, b'reviewed'), (0, 0o644, b'different')):
                with self.subTest(uid=uid, mode=mode), self.assertRaises(ConfigError):
                    source.stat.return_value = Mock(st_uid=uid, st_mode=mode)
                    installer.publish_source(content)
            source.stat.return_value = Mock(st_uid=0, st_mode=0o644)
            installer.publish_source(b'reviewed')
        self.run.assert_not_called()
        self.assertEqual(self.source.read_bytes(), b'reviewed')

    def test_source_race_unlinks_only_staging_file_and_skips_install(self):
        def race(argv, **kwargs):
            if argv[:2] == ['sudo', 'ln']:
                self.source.write_bytes(b'other')
                raise subprocess.CalledProcessError(1, argv)
            return self.command(argv, **kwargs)

        self.run.side_effect = race
        with self.assertRaises(subprocess.CalledProcessError):
            installer.install()
        self.assertEqual(self.source.read_bytes(), b'other')
        self.assertEqual(self.run.call_args.args[0], ['sudo', 'unlink', str(self.stage)])
        self.assertFalse(any('apt-get' in call.args[0] for call in self.run.call_args_list))

    def test_default_dependency_command_does_not_install_docker(self):
        self.which.side_effect = lambda name: None if name == 'docker' else name
        with patch.object(setup, 'platform_check'), patch.object(Path, 'exists', return_value=True), \
                patch.object(installer, 'install') as install, patch.object(setup, 'docker') as docker:
            with self.assertRaisesRegex(ConfigError, 'Install Docker'):
                setup.install_deps()
            install.assert_not_called()
            docker.assert_not_called()
        self.download.assert_not_called()
        self.assertFalse(any('docker-ce' in call.args[0] for call in self.run.call_args_list))

    def test_opt_in_validates_host_before_base_packages_and_checks_compose(self):
        def which(name):
            if name != 'docker' or any('docker-ce' in call.args[0] for call in self.run.call_args_list):
                return name
            return None

        self.which.side_effect = which
        with patch.object(setup, 'platform_check'), patch.object(setup, 'Path') as path, \
                patch.object(setup, 'docker') as docker, patch('builtins.print'):
            path.return_value.exists.return_value = True
            self.release.write_text('ID=raspbian\nVERSION_CODENAME=unknown\n')
            with self.assertRaises(ConfigError):
                setup.install_deps(with_docker=True)
            self.assertEqual([call.args[0] for call in self.run.call_args_list], [['dpkg', '--print-architecture']])
            self.release.write_text('ID=raspbian\nVERSION_CODENAME=trixie\n')
            self.source.write_bytes(b'foreign configuration')
            with self.assertRaises(ConfigError):
                setup.install_deps(with_docker=True)
            self.assertTrue(all(call.args[0][0] == 'dpkg' for call in self.run.call_args_list))
            self.assertEqual(self.source.read_bytes(), b'foreign configuration')
            self.source.unlink()
            self.download.return_value = io.BytesIO(self.key)
            setup.install_deps(with_docker=True)
            docker.assert_called_once_with('compose', 'version')
        commands = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(sum(argv[:3] == ['sudo', 'apt-get', 'update'] for argv in commands), 1)
        installs = [argv for argv in commands if argv[:3] == ['sudo', 'apt-get', 'install']]
        self.assertEqual(len(installs), 2)
        self.assertIn('docker-ce', installs[0])
        self.assertIn('restic', installs[1])
        for command in installs:
            self.assertTrue({'--no-remove', '--no-upgrade'} <= set(command))


if __name__ == '__main__':
    unittest.main()
