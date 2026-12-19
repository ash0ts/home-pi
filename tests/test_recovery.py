#!/usr/bin/env python3
"""Failure recovery, mount identities, archive boundaries and real encryption."""
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import backup
import modules
import restore
from lib import config, recovery
from lib.config import ConfigError

SNAPSHOT = 'b' * 64


def completed(output=''):
    return subprocess.CompletedProcess([], 0, output, '')


def make_tar(path, members=None):
    with tarfile.open(path, 'w') as archive:
        if members is None:
            info = tarfile.TarInfo('state.txt')
            info.size = len(b'recovery-fixture-sensitive')
            info.uid = 1234
            info.gid = 5678
            info.mode = 0o640
            archive.addfile(info, io.BytesIO(b'recovery-fixture-sensitive'))
        else:
            for info in members:
                archive.addfile(info)


class ArchiveStreamTests(unittest.TestCase):
    def test_archive_uses_managed_stream_with_private_binary_file(self):
        def stream(*args, stdout, timeout):
            self.assertEqual(args, ('cp', '-a', 'container:/path with spaces/.', '-'))
            self.assertEqual(os.fstat(stdout.fileno()).st_mode & 0o777, 0o600)
            self.assertEqual(timeout, 1800)
            stdout.write(b'\x00' * 1024)
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(backup, 'docker_stream', stream):
            archive = Path(temp) / 'state.tar'
            backup.copy_archive('container', '/path with spaces/', archive)
            self.assertEqual(archive.read_bytes(), b'\x00' * 1024)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / 'checkout'
        self.root.mkdir()
        (self.root / 'local').mkdir()
        (self.root / 'config').mkdir()
        self.env_file = self.root / '.env'
        self.env_file.write_text('COMPOSE_PROJECT_NAME=fixture\n')
        self.env_file.chmod(0o600)
        self.password = self.base / 'password'
        self.password.write_text('test-only-encryption-credential\n')
        self.password.chmod(0o600)
        self.repository = self.base / 'encrypted'
        cfg = self.root / 'local/backup.env'
        cfg.write_text('RESTIC_REPOSITORY=' + str(self.repository) + '\nRESTIC_PASSWORD_FILE=' + str(self.password) + '\n')
        cfg.chmod(0o600)
        self.policy = {'schema_version': 1, 'services': {
            'app': [{'target': '/data', 'kind': 'essential', 'consistency': 'stop'}]}}
        (self.root / 'config/state-policy.json').write_text(json.dumps(self.policy))
        self.model = {'services': {'app': {'volumes': [
            {'type': 'volume', 'source': 'app_data', 'target': '/data'}]}},
            'volumes': {'app_data': {'name': 'existing_volume_identity'}}}
        self.details = {'id': 'c' * 64, 'running': True, 'image_id': 'sha256:' + 'd' * 64,
                        'image_reference': 'fixture/image:1', 'project': 'fixture', 'service': 'app',
                        'mounts': [{'Type': 'volume', 'Name': 'existing_volume_identity',
                                    'Source': '/var/lib/docker/volumes/existing_volume_identity/_data',
                                    'Destination': '/data', 'RW': True}]}
        self.events = []
        self.patches = [mock.patch('modules.metadata_for_services', return_value={}),
                        mock.patch.object(modules, 'ROOT', self.root),
                        mock.patch.object(backup, 'ROOT', self.root),
                        mock.patch.object(restore, 'ROOT', self.root),
                        mock.patch.object(backup, 'load_env', lambda: {'COMPOSE_PROJECT_NAME': 'fixture'}),
                        mock.patch.object(backup, 'compose_model', lambda: self.model),
                        mock.patch.object(backup, 'docker', self.docker),
                        mock.patch.object(backup, 'copy_archive', self.copy),
                        mock.patch.object(backup, 'source_commit', lambda: 'a' * 40),
                        mock.patch.object(backup, 'run_compose', side_effect=AssertionError('Unexpected Compose command'))]
        for patch in self.patches:
            patch.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(lambda: [patch.stop() for patch in reversed(self.patches)])

    def docker(self, *args, **kwargs):
        self.events.append(args[0])
        if args[0] == 'ps':
            if 'label=com.docker.compose.service=missing' in args:
                return completed()
            return completed('c' * 12 + '\n')
        if args[0] == 'inspect':
            if args[2] != backup.INSPECT:
                return completed(json.dumps([args[-1], 'running', 'healthy']))
            return completed(json.dumps(self.details))
        if args[:2] == ('image', 'inspect'):
            return completed(json.dumps(['fixture/image@sha256:' + 'd' * 64]))
        return completed()

    def copy(self, container, target, archive):
        self.events.append('copy')
        make_tar(archive)

    def fake_restic(self, args, env, cwd=None):
        self.events.append('restic-' + args[0])
        if args[0] == 'backup':
            self.assertLess(self.events.index('start'), len(self.events) - 1)
            self.assertFalse((self.root / recovery.WRITER_MARKER).exists())
            self.tags = [args[i + 1] for i, arg in enumerate(args) if arg == '--tag']
            self.manifest = json.loads((cwd / 'manifest.json').read_text())
            return completed(json.dumps({'message_type': 'summary', 'snapshot_id': SNAPSHOT}))
        if args[0] == 'snapshots':
            return completed(json.dumps([{'id': SNAPSHOT}] if SNAPSHOT in args else []))
        self.fail('unexpected restic operation')

    def test_restore_parent_traversal_rejected_before_io(self):
        target = self.root / '.context' / '..' / 'pihole' / 'quarantine'
        with mock.patch.object(restore, 'restic') as command:
            with self.assertRaises(ConfigError):
                restore.restore_snapshot(SNAPSHOT, target, True)
            command.assert_not_called()
        self.assertFalse((self.root / 'pihole' / 'quarantine').exists())

    def test_local_repository_requires_explicit_test_flag(self):
        with self.assertRaisesRegex(ConfigError, 'off-device'):
            backup.create_backup(['app'])
        self.assertNotIn('stop', self.events)

    def test_backup_restarts_before_upload_and_private_marker(self):
        with mock.patch.object(backup, 'restic', self.fake_restic):
            result = backup.create_backup(['app'], allow_local_repository=True)
        self.assertEqual(result['snapshot_id'], SNAPSHOT)
        self.assertTrue(result['local_test_only'])
        self.assertFalse((self.root / 'local/backup-stage').exists())
        self.assertEqual((self.root / 'local/last-backup.json').stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.root / 'local/last-full-backup.json').exists())
        self.assertEqual(self.events.count('stop'), 1)
        self.assertEqual(self.events.count('start'), 1)
        self.assertEqual(self.tags, ['home-pi', 'home-pi-full'])
        self.assertEqual(self.manifest['installed_source_commits'], {})

    def test_partial_failed_and_local_runs_preserve_the_full_backup(self):
        latest = self.root / 'local/last-backup.json'
        full = self.root / 'local/last-full-backup.json'
        with mock.patch.object(backup, 'repository_environment', return_value=({}, True)), \
                mock.patch.object(backup, 'restic', self.fake_restic):
            result = backup.create_backup()
            self.assertEqual(full.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(full.read_text()), result)
            self.model['services']['missing'] = {}
            self.policy['services']['missing'] = []
            (self.root / 'config/state-policy.json').write_text(json.dumps(self.policy))
            self.events.clear()
            with self.assertRaisesRegex(ConfigError, 'exactly one existing container'):
                backup.create_backup()
            self.assertNotIn('stop', self.events)
            self.assertNotIn('restic-backup', self.events)
            self.assertEqual(json.loads(latest.read_text()), result)
            self.assertEqual(json.loads(full.read_text()), result)
            partial = backup.create_backup(['app'])
            self.assertEqual(self.tags, ['home-pi', 'home-pi-scoped', 'services-app'])
            self.assertEqual(json.loads(latest.read_text()), partial)
            self.assertEqual(json.loads(full.read_text()), result)
            del self.model['services']['missing']
            with mock.patch.object(backup, 'restic', side_effect=[
                    completed('[]'), completed(json.dumps({'message_type': 'summary', 'snapshot_id': SNAPSHOT})),
                    completed('[]')]):
                with self.assertRaisesRegex(ConfigError, 'could not be verified'):
                    backup.create_backup()
            self.assertEqual(json.loads(full.read_text()), result)
        with mock.patch.object(backup, 'restic', self.fake_restic):
            backup.create_backup(allow_local_repository=True)
        self.assertTrue(json.loads(latest.read_text())['local_test_only'])
        self.assertEqual(json.loads(full.read_text()), result)

    def test_full_backup_age_and_current_coverage_are_redacted(self):
        with mock.patch.object(backup, 'repository_environment', return_value=({}, True)), \
                mock.patch.object(backup, 'restic', self.fake_restic), \
                mock.patch.object(backup, 'now', return_value='2026-10-06T00:00:00Z'):
            backup.create_backup(['app'])
        limit = datetime(2026, 10, 7, 12, tzinfo=timezone.utc)
        status, evidence, action = recovery.full_backup_status(self.root, {'app'}, limit)
        self.assertEqual((status, action), ('PASS', ''))
        self.assertIn('36h', evidence)
        self.assertIn('1 of 1', evidence)
        self.assertNotIn(SNAPSHOT, evidence)
        stale = recovery.full_backup_status(self.root, {'app'}, limit + timedelta(seconds=1))
        self.assertEqual(stale[0], 'FAIL')
        self.assertIn('36 hours', stale[1])
        self.assertTrue(stale[2])
        changed = recovery.full_backup_status(self.root, {'app', 'private-new-service'}, limit)
        self.assertEqual(changed[0], 'FAIL')
        self.assertIn('1 of 2', changed[1])
        self.assertNotIn('private-new-service', str(changed))
        self.assertTrue(changed[2])

    def test_missing_unsafe_and_invalid_records_do_not_establish_backup_coverage(self):
        path = self.root / 'local/last-full-backup.json'
        now = datetime(2026, 10, 7, tzinfo=timezone.utc)
        def check():
            result = recovery.full_backup_status(self.root, {'app'}, now)
            self.assertEqual(result[0], 'NEEDS_CONFIGURATION')
            self.assertTrue(result[2])
            self.assertNotIn('private-fixture', str(result))
        check()
        self.assertFalse(path.exists())
        path.write_text('invalid private-fixture')
        path.chmod(0o600)
        check()
        record = {'schema_version': 1, 'completed_at': '2026-10-06T23:00:00Z', 'services': ['app'],
                  'snapshot_id': SNAPSHOT, 'local_test_only': False, 'off_device_required': True}
        for override in [{'schema_version': True}, {'local_test_only': True}, {'off_device_required': False},
                         {'completed_at': '2026-10-07T00:00:01Z'}, {'completed_at': '2026-10-06T12:00:00'},
                         {'completed_at': '0001-01-01T00:00:00+23:00'}, {'completed_at': '9999-12-31T23:59:59-23:00'},
                         {'completed_at': '2026-10-06T23:00:00+00:60'}, {'completed_at': None},
                         {'services': []}, {'services': ['app', 'app']}, {'services': ['app', {}]},
                         {'services': ['app', 'unsafe private-fixture']}, {'snapshot_id': 'private-fixture'}]:
            with self.subTest(override=override):
                path.write_text(json.dumps({**record, **override}))
                check()
        path.write_text(json.dumps({**record, 'completed_at': '2026-10-07T02:00:00.123456+03:00'}))
        self.assertEqual(recovery.full_backup_status(self.root, {'app'}, now)[0], 'PASS')
        self.assertEqual(recovery.full_backup_status(self.root, set(), now)[0], 'NEEDS_CONFIGURATION')
        path.chmod(0o644)
        check()
        path.chmod(0o600)
        target = path.rename(self.base / 'real-marker')
        path.symlink_to(target)
        check()

    def test_failed_copy_still_restarts_and_does_not_mark_success(self):
        with mock.patch.object(backup, 'restic', self.fake_restic), mock.patch.object(backup, 'copy_archive', side_effect=ConfigError('copy failed')):
            with self.assertRaises(ConfigError):
                backup.create_backup(['app'], allow_local_repository=True)
        self.assertIn('start', self.events)
        self.assertNotIn('restic-backup', self.events)
        self.assertFalse((self.root / 'local/backup-stage').exists())
        self.assertFalse((self.root / 'local/last-backup.json').exists())

    def test_missing_or_wrong_disk_blocks_capture_but_unrelated_scope_works(self):
        disk = self.base / 'external'
        disk.mkdir()
        self.model['services']['files'] = {'volumes': [
            {'type': 'bind', 'source': str(disk), 'target': '/data'}]}
        (self.root / 'local/storage.json').write_text(json.dumps({
            'mounts': [{'path': str(disk), 'device': disk.stat().st_dev + 1}]}))
        full = self.root / recovery.FULL_BACKUP_MARKER
        full.write_text('previous')
        with mock.patch.object(backup, 'repository_environment', return_value=({}, True)), \
                mock.patch.object(backup, 'restic', self.fake_restic):
            for mounted, message in [(False, 'not mounted'), (True, 'device identity')]:
                with self.subTest(mounted=mounted), mock.patch('os.path.ismount', return_value=mounted):
                    with self.assertRaisesRegex(ConfigError, message):
                        backup.create_backup()
                self.assertNotIn('stop', self.events)
                self.assertNotIn('restic-backup', self.events)
                self.assertFalse((self.root / 'local/last-backup.json').exists())
            backup.create_backup(['app'])
        self.assertEqual(full.read_text(), 'previous')

    def test_cancellation_during_pause_recovers_only_current_writer_and_aborts(self):
        marker = self.root / recovery.WRITER_MARKER
        original = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}

        def interrupt(operation, identifier):
            if operation != phase:
                return
            self.assertEqual(json.loads(marker.read_text())['container_id'], identifier)
            self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
            self.assertTrue(callable(signal.getsignal(sig)))
            self.assertIsNot(signal.getsignal(sig), original[sig])
            signal.raise_signal(sig)

        def docker(*args, **kwargs):
            result = self.docker(*args, **kwargs)
            interrupt(args[0], args[-1])
            return result

        def copy(container, target, archive):
            interrupt('copy', container)
            self.copy(container, target, archive)

        for phase, sig in [('stop', signal.SIGHUP), ('copy', signal.SIGTERM), ('start', signal.SIGINT),
                           ('inspect', signal.SIGTERM)]:
            self.events.clear()
            with self.subTest(phase=phase), mock.patch.object(backup, 'docker', docker), \
                    mock.patch.object(backup, 'inventory', return_value=self.per_service_records()), \
                    mock.patch.object(backup, 'copy_archive', copy), mock.patch.object(backup, 'restic', self.fake_restic):
                with self.assertRaisesRegex(ConfigError, 'interrupted'):
                    backup.create_backup(allow_dns_interruption=True, allow_local_repository=True)
                self.assertEqual(self.events.count('stop'), 1)
                self.assertEqual(self.events[-2:], ['start', 'inspect'])
                self.assertNotIn('restic-backup', self.events)
                self.assertFalse(marker.exists())
                self.assertFalse((self.root / 'local/last-backup.json').exists())
                self.assertFalse((self.root / 'local/backup-stage').exists())
                self.assertEqual({key: signal.getsignal(key) for key in original}, original)

    def test_unconfirmed_restart_preserves_private_evidence_and_blocks_next_writer(self):
        marker = self.root / recovery.WRITER_MARKER
        with mock.patch.object(backup, 'inventory', return_value=self.per_service_records()), \
                mock.patch.object(backup, 'restic', self.fake_restic), \
                mock.patch.object(backup, 'wait_for_writer', side_effect=ConfigError('sensitive')):
            with self.assertRaisesRegex(ConfigError, 'backup-writer.json') as error:
                backup.create_backup(allow_dns_interruption=True, allow_local_repository=True)
            self.assertNotIn('sensitive', str(error.exception))
            private = marker.read_bytes()
            row = json.loads(private)
            self.assertEqual((row['project'], row['service'], row['container_id']), ('fixture', 'pihole', 'pihole-id'))
            self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
            with self.assertRaisesRegex(ConfigError, 'backup-writer.json'):
                backup.create_backup(allow_dns_interruption=True, allow_local_repository=True)
        self.assertEqual(marker.read_bytes(), private)
        self.assertEqual(self.events.count('stop'), 1)
        self.assertNotIn('restic-backup', self.events)
        self.assertFalse((self.root / 'local/last-backup.json').exists())

    def test_restart_requires_exact_identity_and_healthy_or_stable_running(self):
        def observation(state='running', health='healthy', identifier='original'):
            return completed(json.dumps([identifier, state, health]))
        with mock.patch.object(backup, 'docker', return_value=observation(identifier='other')):
            with self.assertRaisesRegex(ConfigError, 'identity'):
                backup.wait_for_writer('original')
        for results in [[observation(health='starting'), observation()],
                        [observation(health='none'), observation('restarting', 'none'),
                         observation(health='none'), observation(health='none')]]:
            with mock.patch.object(backup, 'docker', side_effect=results) as docker, mock.patch('time.sleep'):
                backup.wait_for_writer('original')
                self.assertEqual(docker.call_count, len(results))
        with mock.patch.object(backup, 'docker', return_value=observation(health='unhealthy')), \
                mock.patch('time.sleep'), mock.patch('time.monotonic', side_effect=[0, 0, 121]):
            with self.assertRaisesRegex(ConfigError, 'readiness window'):
                backup.wait_for_writer('original')

    def test_installed_revisions_match_inventory_and_never_default_to_checkout(self):
        marker = self.root / 'local/current-deployment.json'
        for image in (self.details['image_id'], 'different'):
            marker.write_text(json.dumps({'schema_version': 1, 'services': {
                'app': {'image_id': image, 'source_commit': 'e' * 40}}}))
            with mock.patch.object(backup, 'restic', self.fake_restic):
                backup.create_backup(allow_local_repository=True)
            self.assertEqual(self.manifest['source_commit'], 'a' * 40)
            self.assertEqual(self.manifest['installed_source_commits'], {} if image == 'different' else {'app': 'e' * 40})
        self.events.clear()
        with mock.patch.object(backup, 'restic', self.fake_restic):
            for invalid in [{}, {'missing': 'e' * 40}, {'app': 'malformed'}]:
                with self.assertRaises(ConfigError):
                    backup.create_backup(allow_local_repository=True, previous_source_commits=invalid)
        self.assertNotIn('stop', self.events)

    def per_service_records(self):
        self.model['services'] = {'pihole': {}, 'webtop': {}}
        return [{'service': name, 'container_id': name + '-id', 'was_running': True,
                 'mounts': [{'target': '/data', 'kind': 'essential', 'consistency': 'stop'}]}
                for name in ('pihole', 'webtop')]

    def test_each_writer_restarts_before_next_service_is_paused(self):
        events = []
        records = self.per_service_records()
        def docker(*args, **kwargs):
            events.append((args[0], args[-1]))
            return self.docker(*args, **kwargs)
        def copy(container, target, archive):
            events.append(('copy', container))
            make_tar(archive)
        def restic(args, env, cwd=None):
            if args[0] == 'backup':
                events.append(('upload', 'all'))
                return completed(json.dumps({'message_type': 'summary', 'snapshot_id': SNAPSHOT}))
            return completed(json.dumps([{'id': SNAPSHOT}] if SNAPSHOT in args else []))
        with mock.patch.object(backup, 'inventory', return_value=records), mock.patch.object(backup, 'docker', side_effect=docker), mock.patch.object(backup, 'copy_archive', side_effect=copy), mock.patch.object(backup, 'restic', side_effect=restic):
            backup.create_backup(['pihole', 'webtop'], allow_dns_interruption=True, allow_local_repository=True)
        self.assertEqual(events, [('stop', 'pihole-id'), ('copy', 'pihole-id'), ('start', 'pihole-id'), ('inspect', 'pihole-id'),
                                  ('stop', 'webtop-id'), ('copy', 'webtop-id'), ('start', 'webtop-id'), ('inspect', 'webtop-id'), ('upload', 'all')])
        self.assertTrue(all('capture_started_at' in row and 'captured_at' in row for row in records))

    def test_stop_failure_restarts_only_attempted_writer_and_leaves_future_service_untouched(self):
        events = []
        def docker(*args, **kwargs):
            events.append((args[0], args[-1]))
            if args[0] == 'stop':
                raise ConfigError('stop timed out')
            return self.docker(*args, **kwargs)
        with mock.patch.object(backup, 'inventory', return_value=self.per_service_records()), mock.patch.object(backup, 'docker', side_effect=docker), mock.patch.object(backup, 'restic', side_effect=lambda *a, **kw: completed('[]')):
            with self.assertRaises(ConfigError):
                backup.create_backup(['pihole', 'webtop'], allow_dns_interruption=True, allow_local_repository=True)
        self.assertEqual(events, [('stop', 'pihole-id'), ('start', 'pihole-id'), ('inspect', 'pihole-id')])
        self.assertFalse((self.root / 'local/last-backup.json').exists())

    def test_later_copy_failure_leaves_previously_archived_dns_running(self):
        events = []
        def docker(*args, **kwargs):
            events.append((args[0], args[-1]))
            return self.docker(*args, **kwargs)
        def copy(container, target, archive):
            events.append(('copy', container))
            if container == 'webtop-id':
                raise ConfigError('copy failed')
            make_tar(archive)
        with mock.patch.object(backup, 'inventory', return_value=self.per_service_records()), mock.patch.object(backup, 'docker', side_effect=docker), mock.patch.object(backup, 'copy_archive', side_effect=copy), mock.patch.object(backup, 'restic', side_effect=lambda *a, **kw: completed('[]')):
            with self.assertRaises(ConfigError):
                backup.create_backup(['pihole', 'webtop'], allow_dns_interruption=True, allow_local_repository=True)
        self.assertEqual(events, [('stop', 'pihole-id'), ('copy', 'pihole-id'), ('start', 'pihole-id'), ('inspect', 'pihole-id'),
                                  ('stop', 'webtop-id'), ('copy', 'webtop-id'), ('start', 'webtop-id'), ('inspect', 'webtop-id')])
        self.assertFalse((self.root / 'local/last-backup.json').exists())

    def test_failed_upload_keeps_service_running_without_success_marker(self):
        def fail(args, env, cwd=None):
            if args[0] == 'backup':
                raise ConfigError('incomplete backup')
            return self.fake_restic(args, env, cwd)
        with mock.patch.object(backup, 'restic', fail):
            with self.assertRaises(ConfigError):
                backup.create_backup(['app'], allow_local_repository=True)
        self.assertEqual(self.events.count('start'), 1)
        self.assertFalse((self.root / 'local/last-backup.json').exists())

    def test_stopped_writer_is_not_started(self):
        self.details['running'] = False
        with mock.patch.object(backup, 'restic', lambda a, e, cwd=None: completed(json.dumps({'message_type': 'summary', 'snapshot_id': SNAPSHOT})) if a[0] == 'backup' else completed(json.dumps([{'id': SNAPSHOT}] if SNAPSHOT in a else []))):
            backup.create_backup(['app'], allow_local_repository=True)
        self.assertNotIn('stop', self.events)
        self.assertNotIn('start', self.events)

    def test_unknown_mount_and_wrong_named_volume_fail_before_stop(self):
        self.details['mounts'].append({'Type': 'volume', 'Name': 'unclassified', 'Source': '/unknown', 'Destination': '/other', 'RW': True})
        with mock.patch.object(backup, 'restic', self.fake_restic):
            with self.assertRaisesRegex(ConfigError, 'Unclassified'):
                backup.create_backup(['app'], allow_local_repository=True)
        self.assertNotIn('stop', self.events)
        self.details['mounts'].pop()
        self.details['mounts'][0]['Name'] = 'replacement-empty-volume'
        with mock.patch.object(backup, 'restic', self.fake_restic):
            with self.assertRaisesRegex(ConfigError, 'identity'):
                backup.create_backup(['app'], allow_local_repository=True)

    def test_dns_stop_requires_explicit_continuity_acknowledgement(self):
        self.model['services']['pihole'] = self.model['services'].pop('app')
        self.details['service'] = 'pihole'
        self.policy['services']['pihole'] = self.policy['services'].pop('app')
        (self.root / 'config/state-policy.json').write_text(json.dumps(self.policy))
        with mock.patch.object(backup, 'restic', self.fake_restic):
            with self.assertRaisesRegex(ConfigError, 'DNS continuity'):
                backup.create_backup(['pihole'], allow_local_repository=True)
        self.assertNotIn('stop', self.events)

    def test_restore_refuses_existing_destination_and_short_snapshot(self):
        with self.assertRaisesRegex(ConfigError, '64-character'):
            restore.restore_snapshot('latest', self.base / 'new')
        with self.assertRaisesRegex(ConfigError, 'must not exist'):
            restore.restore_snapshot(SNAPSHOT, self.base, True)

    def test_tar_path_and_link_escapes_and_devices_are_refused(self):
        cases = []
        traversal = tarfile.TarInfo('../escape')
        cases.append([traversal])
        absolute = tarfile.TarInfo('/absolute')
        cases.append([absolute])
        link = tarfile.TarInfo('link'); link.type = tarfile.SYMTYPE; link.linkname = '../outside'
        cases.append([link])
        parent = tarfile.TarInfo('dir'); parent.type = tarfile.SYMTYPE; parent.linkname = 'other'
        child = tarfile.TarInfo('dir/file')
        cases.append([parent, child])
        device = tarfile.TarInfo('device'); device.type = tarfile.CHRTYPE
        cases.append([device])
        for index, members in enumerate(cases):
            with self.subTest(index=index):
                path = self.base / (str(index) + '.tar')
                make_tar(path, members)
                with self.assertRaises(ConfigError):
                    recovery.archive_members(path)

    def test_settings_change_during_render_or_archive_prevents_snapshot(self):
        def changed_render():
            config.atomic_write(self.env_file, 'COMPOSE_PROJECT_NAME=fixture\nCREDENTIAL_FILE=other\n')
            return self.model

        def changed_copy(*args):
            self.copy(*args)
            config.atomic_write(self.env_file, 'COMPOSE_PROJECT_NAME=fixture\nCREDENTIAL_FILE=new\n')

        with mock.patch.object(backup, 'restic', self.fake_restic):
            with mock.patch.object(backup, 'compose_model', changed_render), self.assertRaisesRegex(ConfigError, 'settings changed'):
                backup.create_backup(allow_local_repository=True)
            self.assertNotIn('stop', self.events)
            with mock.patch.object(backup, 'copy_archive', changed_copy), self.assertRaisesRegex(ConfigError, 'settings changed'):
                backup.create_backup(allow_local_repository=True)
        self.assertIn('start', self.events)
        self.assertNotIn('restic-backup', self.events)

    def test_corrupt_archive_fails_checksum_before_extraction(self):
        target = self.base / 'restore'
        (target / 'archives').mkdir(parents=True)
        archive = target / 'archives/app-0.tar'
        make_tar(archive)
        manifest = {'schema_version': 1, 'services': [{'service': 'app', 'mounts': [
            {'archive': 'archives/app-0.tar', 'sha256': '0' * 64, 'restore_path': 'state/app/0'}]}]}
        (target / 'manifest.json').write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ConfigError, 'checksum'):
            restore.validate_restore(target)
        self.assertFalse((target / 'state').exists())

    def test_home_evidence_included_in_private_config_and_forget_protects_full_backup(self):
        evidence = self.root / 'local/home-evidence.json'
        evidence.write_text('{"schema_version":1,"checks":[]}\n')
        evidence.chmod(0o600)
        stage = self.base / 'stage'
        stage.mkdir()
        copied = backup.copy_private_config(stage, self.model, ['app'])
        self.assertIn('config/local/home-evidence.json', {row['path'] for row in copied})
        full = self.root / recovery.FULL_BACKUP_MARKER
        full.write_text(json.dumps({'snapshot_id': SNAPSHOT}))
        full.chmod(0o600)
        groups = [{'keep': [], 'remove': [{'id': SNAPSHOT}]}]
        with mock.patch.object(backup, 'restic', return_value=completed(json.dumps(groups))):
            preview = backup.forget_snapshots(apply=False, allow_local_repository=True)
            self.assertTrue(preview['dry_run'])
            self.assertEqual(preview['remove_ids'], [SNAPSHOT])
            with self.assertRaisesRegex(ConfigError, 'Refusing to forget'):
                backup.forget_snapshots(apply=True, allow_local_repository=True)

    def test_retention_binds_review_to_the_exact_inventory_and_fails_closed(self):
        full = self.root / recovery.FULL_BACKUP_MARKER
        current = {'id': SNAPSHOT, 'tags': ['home-pi', 'home-pi-full'], 'hostname': 'fixture'}
        older = dict(current, id='1' * 64)
        groups = [{'keep': [current], 'remove': [older]}]
        def forget(*args, **kwargs):
            return backup.forget_snapshots(*args, allow_local_repository=True, **kwargs)
        with mock.patch.object(backup, 'restic', side_effect=lambda *args: completed(json.dumps(groups))) as calls:
            review = forget()['review']
            for text in (None, 'bad', '{}'):
                if text:
                    full.write_text(text)
                    full.chmod(0o600)
                with self.assertRaises(ConfigError):
                    forget(True, review=review)
            full.write_text(json.dumps(dict(schema_version=1, snapshot_id=SNAPSHOT, off_device_required=True,
                                            services=['app'], completed_at=recovery.now(), local_test_only=False)))
            with self.assertRaises(ConfigError):
                forget(True)
            for extras in ([dict(current, id='2' * 64)], [dict(current, id='3' * 64)]):
                groups[0]['keep'] = [current, *extras]
                with self.assertRaises(ConfigError):
                    forget(True, review=review)
            groups[0]['keep'] = [current]
            for change in (dict(id='3' * 64), dict(hostname='foreign'), dict(tags=['home-pi']),
                           dict(tags=['home-pi', 'home-pi-full', 'home-pi-rollback'])):
                groups[0]['remove'] = [dict(older, **change)]
                with self.assertRaises(ConfigError):
                    forget(True, review=review)
            self.assertTrue(all('--dry-run' in call.args[0] for call in calls.call_args_list))
            groups[0]['remove'] = [older]
            forget(True, review=review)
            self.assertEqual(calls.call_args.args[0], ['forget', '--json', older['id']])

    def test_real_restic_encrypted_backup_restore(self):
        binary = shutil.which('restic')
        if binary is None:
            self.skipTest('restic is unavailable; install restic to run the real encrypted fixture')
        bindir = self.base / 'bin'; bindir.mkdir()
        (bindir / 'restic').symlink_to(binary)
        # Keep restic's per-user cache inside the disposable fixture as well.
        with mock.patch.dict(os.environ, {'HOME': str(self.base), 'PATH': str(bindir) + os.pathsep + os.environ['PATH']}):
            env, _ = recovery.repository_environment(self.root, True)
            recovery.restic(['init'], env)
            previous = {'app': 'b' * 40}
            result = backup.create_backup(['app'], allow_local_repository=True, previous_source_commits=previous)
            destination = self.base / 'restored'
            restored = restore.restore_snapshot(result['snapshot_id'], destination, True)
            self.assertFalse(restored['production_started'])
            self.assertEqual(restored['source_commit'], 'a' * 40)
            self.assertEqual(restored['installed_source_commits'], previous)
            snapshot = json.loads(recovery.restic(['snapshots', '--json', result['snapshot_id']], env).stdout)[0]
            self.assertIn('home-pi-rollback', snapshot['tags'])
            self.assertEqual((destination / 'state/app/0/state.txt').read_bytes(), b'recovery-fixture-sensitive')
            with tarfile.open(destination / 'archives/app-0.tar') as archive:
                self.assertEqual(archive.getmember('state.txt').uid, 1234)
                self.assertEqual(archive.getmember('state.txt').gid, 5678)
            self.assertEqual((destination / 'config/.env').stat().st_mode & 0o777, 0o600)
            for path in self.repository.rglob('*'):
                if path.is_file():
                    self.assertNotIn(b'recovery-fixture-sensitive', path.read_bytes())
            recovery.restic(['check', '--read-data'], env)

    @unittest.skipUnless(shutil.which('restic'), 'restic is required for the retention fixture')
    def test_retention_preview_preserves_earlier_full_copy_and_ignores_legacy(self):
        # Replay the manual's 02:00 full backup and 08:00 monitoring-only backup.
        with mock.patch.dict(os.environ, {'HOME': str(self.base)}):
            env, _ = recovery.repository_environment(self.root, True)
            recovery.restic(['init'], env)
            times = iter(['2026-10-08 02:00:00', '2026-10-09 02:00:00', '2026-10-10 02:00:00', '2026-10-10 08:00:00'])

            def dated_capture(args, env, cwd=None):
                if args[0] == 'backup':
                    stamp = next(times)
                    if stamp.startswith('2026-10-08'):
                        args = ['backup', '--json', '--tag', 'home-pi', *args[args.index('--host'):]]
                    args = [*args[:1], '--time', stamp, *args[1:]]
                return recovery.restic(args, env, cwd)

            with mock.patch.object(backup, 'restic', dated_capture):
                legacy, previous, full = [backup.create_backup(allow_local_repository=True)['snapshot_id'] for _ in range(3)]
                self.model['services']['additional'] = {}
                partial = backup.create_backup(['app'], allow_local_repository=True)['snapshot_id']
            groups = json.loads(recovery.restic([
                'forget', '--host', 'fixture', '--tag', 'home-pi,home-pi-full', '--tag', 'home-pi,home-pi-scoped',
                '--group-by', 'host,paths,tags', '--keep-tag', 'home-pi-rollback',
                '--keep-daily', '7', '--keep-weekly', '4', '--keep-monthly', '6',
                '--dry-run', '--json'], env).stdout)
            self.assertEqual(len(groups), 2)
            self.assertEqual({s['id'] for group in groups for s in group['keep']}, {previous, full, partial})
            self.assertFalse(any(group.get('remove') for group in groups))
            remaining = json.loads(recovery.restic(['snapshots', '--json'], env).stdout)
            self.assertEqual({s['id'] for s in remaining}, {legacy, previous, full, partial})

            # Exercise exact-ID removal only in this disposable local repository.
            marker = self.root / recovery.FULL_BACKUP_MARKER
            config.atomic_write(marker, json.dumps(dict(schema_version=1, snapshot_id=full,
                                services=['app'], off_device_required=True,
                                completed_at=recovery.now(), local_test_only=False)))
            policy = dict(allow_local_repository=True, keep_daily=1, keep_weekly=1, keep_monthly=1)
            preview = backup.forget_snapshots(**policy)
            self.assertEqual(preview['remove_ids'], [previous])
            backup.forget_snapshots(apply=True, review=preview['review'], **policy)
            remaining = json.loads(recovery.restic(['snapshots', '--json'], env).stdout)
            self.assertEqual({s['id'] for s in remaining}, {legacy, full, partial})


if __name__ == '__main__':
    unittest.main()
