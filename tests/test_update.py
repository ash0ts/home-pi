"""Reviewed updates use fake mutations and private temporary operation records."""
import json
import shutil
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'scripts'))
import backup
import modules
import update
from lib.config import ConfigError

CANDIDATE = 'a' * 40
PREVIOUS = 'b' * 40
IMAGE = 'example/reader:1@sha256:' + '1' * 64
SNAPSHOT = 'c' * 64


def row(service='reader', running=True, candidate=False):
    return {'service': service, 'was_running': running, 'image_id': 'sha256:' + ('1' if candidate else '2') * 64,
            'container_id': ('a' if candidate else 'b') * 64,
            'image_reference': IMAGE if candidate else 'example/reader:old', 'repo_digests': ['example/reader@sha256:' + '2' * 64]}


class UpdateTests(unittest.TestCase):
    def test_clean_commit_requires_successful_status_even_with_empty_output(self):
        head = SimpleNamespace(returncode=0, stdout=CANDIDATE + '\n')
        for code, output, expected in [(1, '', None), (0, '?? untracked\n', None), (0, '', CANDIDATE)]:
            status = SimpleNamespace(returncode=code, stdout=output)
            with self.subTest(code=code, output=output), \
                    patch.object(update.subprocess, 'run', side_effect=[head, status]):
                self.assertEqual(update.clean_commit(), expected)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / 'local').mkdir()
        (self.root / '.env').write_text('COMPOSE_PROJECT_NAME=owned-pi\nSECRET=synthetic-private-value\n')
        (self.root / '.env').chmod(0o600)
        (self.root / 'local/selection.json').write_text('{"schema_version":1,"modules":["reader"]}\n')
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(patch.stopall)
        patch.object(update, 'ROOT', self.root).start()
        patch.object(update, 'reject_root').start()
        patch.object(update, 'verify_revision').start()
        patch.object(update, 'static_validation').start()
        patch.object(update, 'selected_model', return_value={'services': {'reader': {'image': IMAGE}}}).start()
        patch.object(update, 'load_env', return_value={'COMPOSE_PROJECT_NAME': 'owned-pi'}).start()
        patch.object(update, 'watchtower_inventory', return_value=None).start()
        patch.object(update, 'state_policy', return_value={}).start()
        patch.object(update, 'inventory', side_effect=[[row()], [row(candidate=True)]]).start()
        self.events = []
        patch.object(update, 'create_backup', side_effect=self.backup).start()
        patch.object(update, 'run_compose', side_effect=self.compose).start()
        patch.object(update, 'doctor', side_effect=lambda *args: self.events.append('doctor')).start()

    def backup(self, **kwargs):
        self.events.append('backup')
        self.assertFalse(kwargs['allow_local_repository'])
        self.assertEqual(kwargs['previous_source_commits'], {'reader': PREVIOUS})
        return {'snapshot_id': SNAPSHOT, 'services': ['reader'], 'off_device_required': True, 'local_test_only': False}

    def compose(self, *args, **kwargs):
        self.events.append(args)
        return SimpleNamespace(stdout='')

    def apply(self, **kwargs):
        return update.apply_update(CANDIDATE, services=['reader'], previous_revision=PREVIOUS, **kwargs)

    def test_backup_precedes_pull_and_scoped_recreate(self):
        result = self.apply()
        self.assertEqual(self.events[0], 'backup')
        self.assertEqual(self.events[1], ('pull', 'reader'))
        command = self.events[2]
        self.assertEqual(command[0], 'up')
        self.assertIn('--no-deps', command)
        self.assertIn('--force-recreate', command)
        self.assertIn('--wait-timeout', command)
        self.assertEqual(command[-1], 'reader')
        self.assertEqual(self.events[-1], 'doctor')
        self.assertEqual(result['status'], 'PASS')
        self.assertEqual(result['snapshot_id'], SNAPSHOT)
        self.assertEqual(update.deployment_state()['pending'], [])
        path = self.root / 'local/last-update.json'
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(list((self.root / 'local/update-history').glob('*.json'))), 1)

    def test_backup_failure_prevents_pull_and_records_safe_failure(self):
        with patch.object(update, 'create_backup', side_effect=ConfigError('SYNTHETIC-SECRET')):
            with self.assertRaises(ConfigError) as error:
                self.apply()
        self.assertNotIn('SYNTHETIC-SECRET', str(error.exception))
        self.assertEqual(self.events, [])
        record = json.loads((self.root / 'local/last-update.json').read_text())
        self.assertEqual(record['status'], 'FAIL')
        self.assertEqual(record['phase'], 'backup')
        self.assertIsNone(record['snapshot_id'])

    def test_bad_pull_stops_before_recreate_and_preserves_snapshot(self):
        def fail(*args, **kwargs):
            self.events.append(args)
            raise ConfigError('SYNTHETIC-SECRET')
        with patch.object(update, 'run_compose', side_effect=fail), self.assertRaises(ConfigError):
            self.apply()
        self.assertEqual(self.events, ['backup', ('pull', 'reader')])
        record = json.loads((self.root / 'local/last-update.json').read_text())
        self.assertEqual(record['phase'], 'pull')
        self.assertEqual(record['snapshot_id'], SNAPSHOT)
        self.assertNotIn('SYNTHETIC-SECRET', json.dumps(record))

    def test_readiness_failure_never_stops_stack_or_downgrades(self):
        with patch.object(update, 'doctor', side_effect=ConfigError('bad health')), self.assertRaises(ConfigError):
            self.apply()
        commands = [event for event in self.events if isinstance(event, tuple)]
        self.assertEqual([command[0] for command in commands], ['pull', 'up'])
        record = json.loads((self.root / 'local/last-update.json').read_text())
        self.assertEqual(record['status'], 'FAIL')
        self.assertIn('matching snapshot', record['next_action'])
        state = update.deployment_state()
        self.assertEqual(state['services'], {})
        self.assertEqual(state['pending'][0]['snapshot_id'], SNAPSHOT)

    def test_local_or_incomplete_backup_is_not_accepted(self):
        with patch.object(update, 'create_backup', return_value={'snapshot_id': SNAPSHOT, 'services': ['reader'], 'local_test_only': True}), self.assertRaises(ConfigError):
            self.apply()
        self.assertFalse(any(isinstance(event, tuple) for event in self.events))

    def test_stopped_service_preserved_before_backup(self):
        with patch.object(update, 'inventory', return_value=[row(running=False)]), self.assertRaisesRegex(ConfigError, 'stopped services'):
            self.apply()
        self.assertEqual(self.events, [])
        self.assertFalse((self.root / 'local/last-update.json').exists())

    def test_active_watchtower_requires_explicit_retirement(self):
        with patch.object(update, 'watchtower_inventory', return_value={'running': True}), self.assertRaisesRegex(ConfigError, 'Watchtower'):
            self.apply()
        self.assertEqual(self.events, [])

    def test_initial_previous_revision_cannot_be_invented(self):
        with self.assertRaisesRegex(ConfigError, 'previous-revision'):
            update.prior_revisions([row()])
        self.assertFalse((self.root / 'local/current-deployment.json').exists())

    def test_namespace_pairs_and_core_scopes(self):
        model = {'services': {'gluetun': {'image': IMAGE}, 'webtop': {'image': IMAGE, 'network_mode': 'service:gluetun'}, 'pihole': {'image': IMAGE}}}
        self.assertEqual(update.update_scope(model, ['gluetun']), ['gluetun', 'webtop'])
        self.assertEqual(update.update_scope(model, ['webtop']), ['gluetun', 'webtop'])
        with self.assertRaisesRegex(ConfigError, 'separate operations'):
            update.update_scope(model, ['pihole', 'webtop'])
        with self.assertRaisesRegex(ConfigError, 'absent'):
            update.update_scope(model, ['unknown'])
        with self.assertRaisesRegex(ConfigError, 'immutable'):
            update.update_scope({'services': {'reader': {'image': 'example/reader:latest'}}}, ['reader'])

    def test_dryrun_has_no_commands_locks_or_files(self):
        before = {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        with patch.object(update, 'git') as git, patch.object(update, 'docker') as docker, patch.object(update, 'command_lock') as lock:
            self.assertEqual(update.main(['--revision', CANDIDATE, '--services', 'reader', '--dry-run']), 0)
            with patch('builtins.print') as output:
                self.assertEqual(update.main(['--reconcile', '--services', 'reader', '--dry-run']), 0)
                self.assertEqual(json.loads(output.call_args.args[0])['operation'], 'reconcile')
        git.assert_not_called()
        docker.assert_not_called()
        lock.assert_not_called()
        self.assertEqual({str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob('*') if path.is_file()}, before)

    def test_private_config_edit_during_pull_prevents_recreation(self):
        def change_config(*args, **kwargs):
            self.events.append(args)
            (self.root / '.env').write_text('COMPOSE_PROJECT_NAME=owned-pi\nSECRET=changed-synthetic-private-value\n')
            return SimpleNamespace(stdout='')
        with patch.object(update, 'run_compose', side_effect=change_config), self.assertRaises(ConfigError) as error:
            self.apply()
        self.assertEqual(self.events, ['backup', ('pull', 'reader')])
        record = json.loads((self.root / 'local/last-update.json').read_text())
        self.assertEqual(record['status'], 'FAIL')
        self.assertEqual(record['snapshot_id'], SNAPSHOT)
        self.assertNotIn('synthetic-private-value', json.dumps(record) + str(error.exception))

    def test_active_secret_file_drift_and_symlink_refused(self):
        secret = self.root / 'local/vpn-key'
        secret.write_text('synthetic-first-key')
        model = {'services': {'reader': {'image': IMAGE, 'secrets': [{'source': 'vpn-key'}]}},
                 'secrets': {'vpn-key': {'file': str(secret)}}}
        first = update.configuration_fingerprint(model)
        secret.write_text('synthetic-second-key')
        self.assertNotEqual(update.configuration_fingerprint(model), first)
        secret.unlink()
        secret.symlink_to(self.root / '.env')
        with self.assertRaisesRegex(ConfigError, 'regular files'):
            update.configuration_fingerprint(model)

    def test_record_clean_deployment_populates_marker_for_fresh_services(self):
        model = {'services': {'reader': {'image': IMAGE}}}
        with patch.object(update, 'clean_commit', return_value=None):
            update.record_clean_deployment(model, ['reader'], 'owned-pi')
        self.assertFalse((self.root / 'local/current-deployment.json').exists())
        with patch.object(update, 'clean_commit', return_value=CANDIDATE), \
                patch.object(update, 'inventory', return_value=[row(candidate=True)]):
            update.record_clean_deployment(model, ['reader'], 'owned-pi')
        marker = self.root / 'local/current-deployment.json'
        self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
        data = json.loads(marker.read_text())
        self.assertEqual(data['services']['reader']['source_commit'], CANDIDATE)

    def test_changed_image_requires_reconciliation_before_retry(self):
        deployment = {'schema_version': 1, 'services': {'reader': {'source_commit': PREVIOUS, 'image_id': row()['image_id'], 'repo_digests': []}}}
        marker = self.root / 'local/current-deployment.json'
        marker.write_text(json.dumps(deployment))
        marker.chmod(0o600)
        with patch.object(update, 'doctor', side_effect=ConfigError('transient probe failure')), self.assertRaises(ConfigError):
            update.apply_update(CANDIDATE, services=['reader'])
        self.assertEqual(json.loads((self.root / 'local/last-update.json').read_text())['phase'], 'readiness')
        with patch.object(update, 'inventory', return_value=[row(candidate=True)]):
            with self.assertRaisesRegex(ConfigError, 'reconcile'):
                self.apply()
            with self.assertRaisesRegex(ConfigError, 'reconcile'):
                update.recreate_services(services=['reader'])
            self.assertEqual(self.events.count('backup'), 1)
            reconciled = update.reconcile_update()
        self.assertEqual(reconciled['status'], 'PASS')
        self.assertEqual(json.loads(marker.read_text())['services']['reader']['source_commit'], CANDIDATE)
        self.assertEqual(update.prior_revisions([row(candidate=True)])[1], {'reader': CANDIDATE})

    def test_interrupted_wait_blocks_same_image_retry_and_retains_backup_evidence(self):
        current = row(candidate=True)
        update.save_deployment({'schema_version': 1, 'services': {'reader': update.deployment_record(PREVIOUS, current)}})

        def interrupt(action, *args, **kwargs):
            if action == 'up':
                pending, = update.deployment_state()['pending']
                self.assertEqual(pending['phase'], 'recreate')
                self.assertEqual(pending['snapshot_id'], SNAPSHOT)
                self.assertEqual(pending['previous_images']['reader']['container_id'], current['container_id'])
                raise KeyboardInterrupt()

        with patch.object(update, 'inventory', return_value=[current]), patch.object(update, 'run_compose', side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.apply()
            with self.assertRaisesRegex(ConfigError, 'pre-update container'):
                update.reconcile_update()
            with self.assertRaisesRegex(ConfigError, 'reconcile'):
                self.apply()
        stage = self.root / 'stage'
        shutil.copytree(self.root / 'local', stage / 'config/local')
        self.assertEqual(backup.installed_revisions(stage, [current], None), {})
        with self.assertRaisesRegex(ConfigError, 'Reconcile'):
            backup.installed_revisions(stage, [current], {'reader': PREVIOUS})
        with patch.object(update, 'inventory', return_value=[dict(current, container_id='d' * 64)]):
            self.assertEqual(update.reconcile_update()['snapshot_id'], SNAPSHOT)

    def test_legacy_wait_failure_survives_an_unrelated_update(self):
        with patch.object(update, 'run_compose', side_effect=[None, ConfigError('timeout')]), self.assertRaises(ConfigError):
            self.apply()
        # A legacy checkout had no pending list, only the operation record.
        (self.root / 'local/current-deployment.json').unlink()
        shutil.rmtree(self.root / 'local/update-history')
        path = self.root / 'local/last-update.json'
        legacy = json.loads(path.read_bytes())
        del legacy['previous_images']['reader']['container_id'], legacy['previous_images']['reader']['releases']
        path.write_text(json.dumps(legacy))
        self.assertEqual(update.deployment_state()['pending'][0]['phase'], 'recreate')
        model = {'services': {'reader': {'image': IMAGE}, 'other': {'image': IMAGE}}}
        other = {'services': ['other'], 'snapshot_id': 'd' * 64, 'off_device_required': True}
        with patch.object(update, 'selected_model', return_value=model), \
                patch.object(update, 'create_backup', return_value=other), \
                patch.object(update, 'inventory', side_effect=[[row('other')], [row('other', candidate=True)]]):
            update.apply_update(CANDIDATE, services=['other'], previous_revision=PREVIOUS)
        self.assertEqual(update.deployment_state()['pending'][0]['snapshot_id'], SNAPSHOT)
        with self.assertRaisesRegex(ConfigError, 'reconcile'):
            update.prior_revisions([row(candidate=True)], previous_revision=PREVIOUS)
        with patch.dict(model['services']['other'], network_mode='service:reader'), self.assertRaisesRegex(ConfigError, 'reconcile'):
            update.prior_revisions([row('other', candidate=True)], model=model)
        with patch.object(update, 'inventory', return_value=[row(candidate=True)]):
            self.assertEqual(update.reconcile_update()['snapshot_id'], SNAPSHOT)
        self.assertEqual(set(update.deployment_state()['services']), {'reader', 'other'})

    def legacy_history(self, phase='readiness'):
        local = self.root / 'local'
        history = local / 'update-history'
        def record(name, snapshot):
            old = row(name, candidate=True)
            return {'schema_version': 1, 'operation': 'update', 'project': 'owned-pi',
                    'services': [name], 'source_commit': CANDIDATE, 'snapshot_id': snapshot,
                    'started_at': '2026-10-01T00:10:00.010000Z', 'previous_source_commits': {name: PREVIOUS},
                    'previous_images': {name: {'image_id': old['image_id'], 'reference': old['image_reference'],
                                               'repo_digests': old['repo_digests']}}}
        failed = dict(record('reader', SNAPSHOT), phase=phase, status='FAIL',
                      observed_at='2026-10-01T00:10:00.200000Z', failed_at='2026-10-01T00:10:00.190000Z')
        other = dict(record('other', 'd' * 64), phase='complete', status='PASS',
                     started_at='2026-10-02T00:00:00Z', completed_at='2026-10-02T00:10:00Z',
                     observed_at='2026-10-02T00:10:00.100000Z')
        marker = {'schema_version': 1, 'services': {
            'reader': update.deployment_record(PREVIOUS, row(candidate=True)),
            'other': update.deployment_record(CANDIDATE, row('other', candidate=True))}}
        update.atomic_write(local / 'current-deployment.json', json.dumps(marker))
        update.atomic_write(history / '20261001T001000-ffffffff.json', json.dumps(failed))
        update.atomic_write(history / '20261002T000000-abcd0000.json', json.dumps(other))
        update.atomic_write(local / 'last-update.json', json.dumps(other))
        return failed

    def test_legacy_history_blocks_hidden_failure_and_protects_staged_recovery_copy(self):
        failed = self.legacy_history()
        local = self.root / 'local'
        before = {path: path.read_bytes() for path in local.rglob('*.json')}
        with patch.object(update, 'inventory', return_value=[row(candidate=True)]), self.assertRaisesRegex(ConfigError, 'reconcile'):
            self.apply()
        self.assertEqual(self.events, [])
        self.assertEqual(update.deployment_state()['pending'], [failed])
        stage = self.root / 'quarantine'
        with patch.object(backup, 'ROOT', self.root):
            files = backup.copy_private_config(stage)
        staged = stage / 'config/local/current-deployment.json'
        self.assertEqual(json.loads(staged.read_bytes())['pending'], [failed])
        self.assertEqual(staged.stat().st_mode & 0o777, 0o600)
        self.assertIn({'path': 'config/local/current-deployment.json', 'sha256': backup.digest(staged)}, files)
        self.assertFalse((stage / 'config/local/update-history').exists())
        self.assertEqual({path: path.read_bytes() for path in local.rglob('*.json')}, before)
        active = [row(candidate=True), row('other', candidate=True)]
        self.assertEqual(backup.installed_revisions(stage, active, None), {'other': CANDIDATE})
        with self.assertRaisesRegex(ConfigError, 'Reconcile'):
            backup.installed_revisions(stage, active[:1], {'reader': PREVIOUS})
        with patch.object(update, 'inventory', return_value=active[:1]):
            update.reconcile_update()
        self.assertEqual(update.deployment_state()['pending'], [])
        self.assertEqual(update.deployment_state()['services']['reader']['source_commit'], CANDIDATE)

    def test_legacy_reconciliation_must_be_later_and_match_the_original_attempt(self):
        failed = self.legacy_history()
        success = dict(failed, phase='complete', status='PASS', completed_at='2026-10-01T00:10:00.300000Z',
                       observed_at='2026-10-01T00:10:00.310000Z')
        del success['failed_at']
        # The random suffix can put reconciliation before its failure in lexical order.
        path = self.root / 'local/update-history/20261001T001000-00000000.json'
        update.atomic_write(path, json.dumps(success))
        self.assertEqual(update.deployment_state()['pending'], [failed])  # Stale installed marker.
        marker = self.root / 'local/current-deployment.json'
        state = json.loads(marker.read_bytes())
        state['services']['reader']['source_commit'] = CANDIDATE
        update.atomic_write(marker, json.dumps(state))
        for changes in ({'snapshot_id': 'e' * 64}, {'source_commit': 'f' * 40}, {'services': ['reader', 'other']},
                        {'started_at': '2026-10-01T00:01:00Z'}, {'completed_at': failed['observed_at']}):
            with self.subTest(changes=changes):
                update.atomic_write(path, json.dumps({**success, **changes}))
                self.assertEqual(update.deployment_state()['pending'], [failed])
        update.atomic_write(path, json.dumps(success))
        # History was updated before the previous build could replace last-update.
        update.atomic_write(self.root / 'local/last-update.json', json.dumps(failed))
        self.assertEqual(update.deployment_state()['pending'], [])
        stage = self.root / 'quarantine'
        with patch.object(backup, 'ROOT', self.root):
            backup.copy_private_config(stage)
        self.assertEqual(backup.installed_revisions(stage, [row(candidate=True)], None), {'reader': CANDIDATE})

    def test_legacy_history_without_a_marker_survives_recovery_and_unsafe_history_is_refused(self):
        failed = self.legacy_history('recreate')
        local = self.root / 'local'
        marker = local / 'current-deployment.json'
        marker.unlink()
        stage = self.root / 'quarantine'
        with patch.object(backup, 'ROOT', self.root):
            backup.copy_private_config(stage)
        self.assertFalse(marker.exists())
        self.assertEqual(update.deployment_state(root=stage / 'config')['pending'], [failed])
        (local / 'update-history/linked.json').symlink_to(local / 'last-update.json')
        with self.assertRaisesRegex(ConfigError, 'regular file'):
            update.deployment_state()
        with patch.object(backup, 'ROOT', self.root), self.assertRaisesRegex(ConfigError, 'regular file'):
            backup.copy_private_config(self.root / 'blocked')

    def test_disjoint_failures_reconcile_independently_and_block_module_changes(self):
        model = {'services': {'reader': {'image': IMAGE}, 'other': {'image': IMAGE}}}
        with patch.object(update, 'doctor', side_effect=ConfigError('not ready')):
            with self.assertRaises(ConfigError):
                self.apply()
            with patch.object(update, 'selected_model', return_value=model), \
                    patch.object(update, 'inventory', return_value=[row('other')]), \
                    patch.object(update, 'create_backup', return_value={
                        'services': ['other'], 'snapshot_id': 'd' * 64, 'off_device_required': True}), \
                    self.assertRaises(ConfigError):
                update.apply_update(CANDIDATE, services=['other'], previous_revision=PREVIOUS)
        with self.assertRaisesRegex(ConfigError, 'Multiple'):
            update.reconcile_update()
        with patch.object(modules, 'ROOT', self.root), patch.object(modules, 'command_lock'), \
                patch.object(modules, 'reject_root'), patch.object(modules, 'selected', return_value=['reading']), \
                patch.object(modules, '_candidate', return_value=[]), \
                patch.object(modules, 'metadata_for_services', side_effect=[{'reader': {}}, {}]), \
                patch.object(modules, 'run_compose') as compose, self.assertRaisesRegex(ConfigError, 'reconcile'):
            modules.change(disable='reading')
        compose.assert_not_called()
        with patch.object(update, 'inventory', return_value=[row(candidate=True)]), \
                patch.object(update, 'command_lock'), patch('builtins.print'):
            self.assertEqual(update.main(['--reconcile', '--services', 'reader']), 0)
        self.assertEqual(update.deployment_state()['pending'][0]['services'], ['other'])

    def test_bad_pending_evidence_refuses_approval_and_does_not_erase_history(self):
        with patch.object(update, 'doctor', side_effect=ConfigError('not ready')), self.assertRaises(ConfigError):
            self.apply()
        before = update.deployment_state()
        with self.assertRaises(ConfigError):
            update.deployment_state('different-project')
        with patch.object(update, 'inventory', side_effect=[[row(candidate=True)], []]), self.assertRaises(ConfigError):
            update.reconcile_update()
        self.assertEqual(update.deployment_state(), before)
        for bad in ({'snapshot_id': ''}, {'previous_images': {'reader': {}}},
                    {'services': ['reader', 'other']}):
            with self.subTest(fields=list(bad)), patch.dict(before['pending'][0], bad):
                update.save_deployment(before)
                with self.assertRaisesRegex(ConfigError, 'pending'):
                    update.prior_revisions([row()], previous_revision=PREVIOUS)

    def test_enabling_an_unrelated_service_keeps_release_identity_and_pending_scope(self):
        installed = dict(row('anime'), releases={'anime': 'c' * 64})
        model = {'services': {'anime': {'image': IMAGE}, 'reader': {'image': IMAGE}}}
        with patch.object(update, 'selected_model', return_value=model), \
                patch.object(update, 'inventory', return_value=[installed]), \
                patch.object(update, 'create_backup', return_value={
                    'services': ['anime'], 'snapshot_id': SNAPSHOT, 'off_device_required': True}), \
                patch.object(update.releases, 'stage'), patch.object(update, 'doctor', side_effect=ConfigError('not ready')), \
                self.assertRaises(ConfigError):
            update.apply_update(CANDIDATE, services=['anime'], previous_revision=PREVIOUS)
        pending, = update.deployment_state()['pending']
        self.assertEqual(pending['previous_images']['anime']['releases'], installed['releases'])
        with patch.object(update, 'clean_commit', return_value=CANDIDATE), \
                patch.object(update, 'inventory', return_value=[row(candidate=True)]) as inventory:
            update.record_clean_deployment(model, ['reader'], 'owned-pi')
            update.record_clean_deployment(model, ['anime'], 'owned-pi')
        inventory.assert_called_once()
        state = update.deployment_state()
        self.assertEqual(state['pending'], [pending])
        self.assertEqual(set(state['services']), {'reader'})

    def test_failure_to_persist_pending_evidence_prevents_recreation(self):
        with patch.object(update, 'save_deployment', side_effect=OSError('disk full')), self.assertRaises(ConfigError):
            self.apply()
        self.assertEqual(self.events, ['backup', ('pull', 'reader')])

    def test_pre_update_backup_rechecks_installed_evidence_before_attributing_data(self):
        stage = self.root / 'stage'
        update.save_deployment({'schema_version': 1, 'services': {'reader': update.deployment_record(PREVIOUS, row())}})
        shutil.copytree(self.root / 'local', stage / 'config/local')
        previous = {'reader': PREVIOUS}
        self.assertEqual(backup.installed_revisions(stage, [row()], previous), previous)
        for changed, revision in [(row(candidate=True), previous), (dict(row(), releases={'media': 'd' * 64}), previous),
                                  (row(), {'reader': CANDIDATE})]:
            with self.assertRaisesRegex(ConfigError, 'changed before backup'):
                backup.installed_revisions(stage, [changed], revision)

    def test_recreate_reloads_config_only_when_image_pin_matches(self):
        with patch.object(update, 'inventory', return_value=[row(candidate=False)]):
            with self.assertRaisesRegex(ConfigError, 'use ./pi update'):
                update.recreate_services(services=['reader'])
        with patch.object(update, 'inventory', return_value=[row(candidate=True)]):
            result = update.recreate_services(services=['reader'])
        self.assertEqual(result['status'], 'PASS')
        self.assertEqual(self.events[0][0], 'up')
        self.assertEqual(self.events[-1], 'doctor')

    def test_chat_model_rechecked_before_a_recreation_or_update(self):
        name = 'private-chat'
        with patch.object(update, 'selected_model', return_value={'services': {name: {'image': IMAGE}}}), \
                patch.object(update, 'inventory', return_value=[row(name, candidate=True)]), \
                patch.object(update.chat_model, 'verify', side_effect=ConfigError('changed model')) as verify, \
                patch.object(update, 'create_backup', return_value={'services': [name], 'off_device_required': True,
                                                                    'local_test_only': False, 'snapshot_id': SNAPSHOT}):
            with self.assertRaisesRegex(ConfigError, 'changed model'):
                update.recreate_services(services=[name])
            with self.assertRaises(ConfigError):
                update.apply_update(CANDIDATE, services=[name], previous_revision=PREVIOUS)
        self.assertEqual(verify.call_count, 2)
        self.assertEqual(self.events, [('pull', name)])


class RevisionTests(unittest.TestCase):
    def test_dirty_or_mismatched_checkout_is_refused(self):
        with patch.object(update, 'git', side_effect=[CANDIDATE, CANDIDATE, ' M docker-compose.yaml']):
            with self.assertRaisesRegex(ConfigError, 'uncommitted'):
                update.verify_revision(CANDIDATE)
        with patch.object(update, 'git', side_effect=[CANDIDATE, PREVIOUS]):
            with self.assertRaisesRegex(ConfigError, 'HEAD'):
                update.verify_revision(CANDIDATE)
        with patch.object(update, 'git') as git:
            with self.assertRaises(ConfigError):
                update.verify_revision('main')
        git.assert_not_called()


class WatchtowerTests(unittest.TestCase):
    def test_retirement_stops_only_verified_owned_id_and_disables_restart(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(update, 'ROOT', Path(directory)):
            identifier = 'e' * 64
            before = {'id': identifier, 'project': 'owned-pi', 'service': 'watchtower', 'running': True, 'restart': 'always', 'image_id': 'sha256:old'}
            after = {**before, 'running': False, 'restart': 'no'}
            calls = []
            def docker(*args, **kwargs):
                calls.append(args)
                if args[0] == 'ps':
                    return SimpleNamespace(stdout=identifier)
                if args[0] == 'inspect':
                    return SimpleNamespace(stdout=json.dumps(after if any(call[0] == 'stop' for call in calls) else before))
                return SimpleNamespace(stdout='')
            with patch.object(update, 'docker', side_effect=docker):
                result = update.retire_watchtower('owned-pi')
            self.assertEqual(result['status'], 'PASS')
            self.assertIn(('update', '--restart=no', identifier), calls)
            self.assertIn(('stop', '--time', '30', identifier), calls)
            self.assertTrue(all('label=com.docker.compose.project=owned-pi' in call for call in calls if call[0] == 'ps'))

    def test_wrong_watchtower_ownership_never_mutates(self):
        calls = []
        def docker(*args, **kwargs):
            calls.append(args)
            return SimpleNamespace(stdout='f' * 64 if args[0] == 'ps' else json.dumps({'id': 'f' * 64, 'project': 'other-project', 'service': 'watchtower', 'running': True}))
        with patch.object(update, 'docker', side_effect=docker), self.assertRaisesRegex(ConfigError, 'ownership'):
            update.retire_watchtower('owned-pi')
        self.assertEqual([call[0] for call in calls], ['ps', 'inspect'])


if __name__ == '__main__':
    unittest.main()
