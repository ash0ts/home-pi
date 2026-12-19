"""No live services. Check emergency containment and independent readiness signals."""
from contextlib import ExitStack, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import access
import doctor
import stop_media
from lib import config


class EmergencyStopTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.object(config, 'ROOT', self.root))
        stack.enter_context(patch.object(stop_media, 'ROOT', self.root))
        stack.enter_context(redirect_stdout(io.StringIO()))
        # A bad VPN key must not force a full Compose render or validation.
        config.atomic_write(self.root / '.env', 'COMPOSE_PROJECT_NAME=fixture\nMEDIA_WIREGUARD_KEY_FILE=./key\n')
        (self.root / 'key').write_text('fixture-only')
        (self.root / 'key').chmod(0o644)
        self.active = {name: f'{index:064x}' for index, name in enumerate(
            (*stop_media.ANIME, *stop_media.MEDIA, 'tailscale', 'pihole', 'gluetun'), 1)}
        self.stopped = []
        self.fault = None
        self.docker = stack.enter_context(patch.object(stop_media, 'docker', side_effect=self.run_docker))

    def run_docker(self, command, *args, **kwargs):
        if command == 'ps':
            self.assertIn('label=com.docker.compose.project=fixture', args)
            name = args[-1].split('=')[-1]
            return SimpleNamespace(stdout=self.active.get(name, ''))
        identifier = args[-1]
        name = next(s for s, i in self.active.items() if identifier == i)
        if command == 'inspect':
            identity = [identifier, 'fixture', str(self.root), name, 'False']
            if self.fault is not None and name == 'media-vpn':
                identity[self.fault] = 'mismatch'
            return SimpleNamespace(stdout=json.dumps(identity))
        self.assertEqual(command, 'stop')
        self.stopped.append(name)
        del self.active[name]
        return SimpleNamespace(stdout='')

    def test_invalid_secrets_do_not_block_a_scoped_stop(self):
        self.assertEqual(stop_media.main(['--anime-only']), 0)
        self.assertEqual(tuple(self.stopped), stop_media.ANIME)
        self.assertIn('media-vpn', self.active)
        self.assertEqual(stop_media.main([]), 0)
        self.assertEqual(tuple(self.stopped), stop_media.ANIME + stop_media.MEDIA)
        self.assertEqual(set(self.active), {'tailscale', 'pihole', 'gluetun'})
        self.assertEqual((self.root / 'key').stat().st_mode & 0o777, 0o644)

    def test_mismatching_identity_blocks_every_stop(self):
        for field in range(5):
            self.fault = field
            with self.assertRaises(config.ConfigError):
                stop_media.main([])
            self.assertFalse(self.stopped)

    def test_dry_run_skips_lock_env_and_daemon(self):
        with patch.object(stop_media, 'load_env', side_effect=AssertionError):
            self.assertEqual(stop_media.main(['--dry-run']), 0)
        self.assertFalse((self.root / '.context').exists())
        self.docker.assert_not_called()


class MediaSafetyTests(unittest.TestCase):
    def test_private_directory_owner_file_and_symlink_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            data = root / 'data'
            data.mkdir(mode=0o700)
            spec = {'user': f'{os.getuid()}:{os.getgid()}'}
            def check(expected):
                result = doctor.ownership_observation('anime', spec, [{'Destination': '/data', 'Source': str(data)}])
                self.assertEqual(result['status'], expected)
            check('PASS')
            data.chmod(0o755)
            check('FAIL')
            data.chmod(0o700)
            for name in ('read.json', 'home.json'):
                config.atomic_write(data / name, '{}')
                check('PASS')
                (data / name).chmod(0o644)
                check('FAIL')
                (data / name).chmod(0o600)
            owner = data / 'owner.json'
            config.atomic_write(owner, '{}')
            check('PASS')
            owner.chmod(0o644)
            check('FAIL')
            owner.rename(root / 'other')
            (root / 'other').chmod(0o600)
            owner.symlink_to(root / 'other')
            check('FAIL')
            data.rename(root / 'stored')
            data.symlink_to(root / 'stored')
            check('FAIL')

    def test_secret_drift_is_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp).resolve() / 'key'
            config.atomic_write(key, 'synthetic-content')
            model = {'services': {'media-vpn': {'secrets': [{'source': 'fixture', 'target': '/run/secrets/fixture'}]}},
                     'secrets': {'fixture': {'file': str(key)}}}
            mounted = dict(Source=str(key), Destination='/run/secrets/fixture', RW=False, Type='bind')
            info = key.stat()
            identity = f'{info.st_dev}:{info.st_ino}:600:{info.st_uid}'
            def check(expected, mounts=None):
                with patch('service_config.docker', return_value=Mock(returncode=0, stdout=identity)):
                    rows = doctor.media_observations('media-vpn', 'fake', model, [mounted] if mounts is None else mounts)
                self.assertEqual(rows[0]['status'], expected)
                self.assertNotIn(str(key), json.dumps(rows))
                self.assertNotIn('synthetic-content', json.dumps(rows))
            check('PASS')
            check('FAIL', [])
            check('FAIL', [mounted, dict(mounted, Destination='/run/secrets')])
            secret, = model['services']['media-vpn']['secrets']
            for target in ('/other/fixture', '../fixture', None, 123):
                secret['target'] = target
                check('FAIL')
            secret['target'] = 'fixture'
            check('PASS')
            for change in (dict(RW=True), dict(Source='other'), dict(Destination='/run/secrets/other')):
                check('FAIL', [dict(mounted, **change)])
            config.atomic_write(key, 'synthetic replacement')
            check('FAIL')
            key.chmod(0o644)
            check('FAIL')
            key.rename(key.parent / 'other')
            key.symlink_to(key.parent / 'other')
            check('FAIL')

    def test_browser_namespace_must_be_the_current_vpn(self):
        owner = 'b' * 64
        model = {'services': {'webtop': {'network_mode': 'service:gluetun'}}}
        with patch.object(doctor, 'run_compose', return_value=Mock(stdout=owner)) as ps, \
                patch.object(doctor, 'docker') as inspect:
            for actual, expected in [('container:' + owner, 'PASS'), ('container:' + 'c'*64, 'FAIL'), ('bridge', 'FAIL')]:
                inspect.return_value.stdout = actual
                row, = doctor.media_observations('webtop', 'web', model, [])
                self.assertEqual(row['status'], expected)
            ps.assert_called_with('ps', '--quiet', 'gluetun')

    def test_anime_cannot_pass_under_an_old_gateway_or_on_the_wrong_port(self):
        with patch.object(access.http.client, 'HTTPConnection') as http:
            for code, body in [(401, b'{"protocol":2}'), (200, b'{"protocol":2}'), (401, b'{}')]:
                http.return_value.getresponse.side_effect = [Mock(status=code), Mock(status=200, read=Mock(return_value=body))]
                if code == 401 and body == b'{"protocol":2}':
                    access.verify_media_listener('anime-gateway', '8092')
                else:
                    with self.assertRaises(config.ConfigError):
                        access.verify_media_listener('anime-gateway', '8092')
            for dav in (207, 401, 308):
                http.return_value.getresponse.side_effect = [Mock(status=401), Mock(status=404), Mock(status=dav)]
                with self.assertRaises(config.ConfigError):
                    access.verify_media_listener('media-gateway', '8090')

    def test_stale_namespace_and_wrong_release_are_independent_failures(self):
        model = {'services': {'anime-bridge': {}}}
        with patch.object(doctor.releases, 'verify_mounts', side_effect=config.ConfigError('private')), \
                patch.object(doctor, 'run_compose', return_value=Mock(stdout='b' * 64)), \
                patch.object(doctor, 'docker') as inspect:
            for char, status in (('a', 'FAIL'), ('b', 'PASS')):
                inspect.return_value.stdout = 'container:' + char * 64
                rows = doctor.media_observations('anime-bridge', 'fixture', model, [])
                self.assertEqual({r['id']: r['status'] for r in rows},
                                 {'release.anime-bridge': 'FAIL', 'namespace.anime-bridge': status})


class PairedBackupTests(unittest.TestCase):
    def test_pause_only_the_two_running_writers_and_recover_in_reverse(self):
        import backup
        names = ['anime', 'pihole', 'torrserver']
        rows = [{'service': name, 'container_id': name + '-id'} for name in names]
        self.assertEqual(list(backup.capture_groups(rows, set(names))), [(rows[0], rows[2]), (rows[1],)])
        self.assertEqual(list(backup.capture_groups(rows, {'pihole', 'anime'})), [(row,) for row in rows])
        with tempfile.TemporaryDirectory() as tmp, patch.object(backup, 'ROOT', Path(tmp)), \
                patch.object(backup, 'docker') as docker, patch.object(backup, 'wait_for_writer'):
            marker = Path(tmp) / backup.WRITER_MARKER
            with self.assertRaisesRegex(config.ConfigError, 'copy failed'):
                with backup.paused_writer(rows[0], 'dummy', rows[2]):
                    self.assertEqual(json.loads(marker.read_text())['companions'], [rows[2]])
                    self.assertEqual([c.args[-1] for c in docker.call_args_list], ['anime-id', 'torrserver-id'])
                    raise config.ConfigError('copy failed')
            self.assertEqual([(c.args[0], c.args[-1]) for c in docker.call_args_list],
                             [('stop', 'anime-id'), ('stop', 'torrserver-id'),
                              ('start', 'torrserver-id'), ('start', 'anime-id')])
            self.assertFalse(marker.exists())

    def test_unconfirmed_queue_restart_still_recovers_library_and_retains_marker(self):
        import backup
        with tempfile.TemporaryDirectory() as tmp, patch.object(backup, 'ROOT', Path(tmp)), \
                patch.object(backup, 'docker'), patch.object(backup, 'wait_for_writer', side_effect=[OSError(), None]) as wait:
            with self.assertRaisesRegex(config.ConfigError, 'backup-writer'):
                with backup.paused_writer({'service': 'anime', 'container_id': 'original'}, 'dummy',
                                          {'service': 'torrserver', 'container_id': 'companion'}):
                    pass
            self.assertEqual([call.args[0] for call in wait.call_args_list], ['companion', 'original'])
            marker = Path(tmp) / backup.WRITER_MARKER
            self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
            record = json.loads(marker.read_text())
            self.assertEqual((record['container_id'], record['companions'][0]['container_id']), ('original', 'companion'))
