"""Disposable runtime trees, fake Docker inventory and deliberately interrupted updates."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import backup
import modules
import releases
import service_config
import update
from lib.config import ConfigError, atomic_write, parse_compose_model

IMAGE = 'fixture:v1@sha256:' + '1' * 64
A, B = 'a' * 40, 'b' * 40


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='release fixture ')))
        for module in (modules, service_config, backup, update):
            stack.enter_context(patch.object(module, 'ROOT', self.root))
        self.env = {'COMPOSE_PROJECT_NAME': 'fixture', 'PUID': str(os.getuid()), 'PGID': str(os.getgid())}
        atomic_write(self.root / '.env', 'COMPOSE_PROJECT_NAME=fixture\n')
        atomic_write(self.root / 'local/selection.json', '{"schema_version":1,"modules":["media","anime"]}')
        self.model = self.checkout('A')

    def checkout(self, version):
        for name, names in releases.FILES.items():
            for relative in names:
                text = version
                if relative == 'app/server.py':
                    text = ("from pathlib import Path\nprint(" + repr(version) +
                            ", Path(__file__).with_name('app.js').read_text())\n")
                atomic_write(self.root / 'modules' / name / relative, text)
            atomic_write(self.root / 'modules' / name / 'compose.yaml',
                         './local/releases/' + name + '/' + '0' * 64 + '/test')
        releases.refresh_pins(self.root)
        roots = {name: (self.root / (self.root / 'modules' / name / 'compose.yaml').read_text()).parent
                 for name in releases.FILES}
        services = {'media-vpn': {'image': IMAGE}}
        for service, mounts in releases.MOUNTS.items():
            volumes = [{'source': str(roots[name] / filename), 'target': target, 'type': 'bind',
                        'read_only': True, 'bind': {'create_host_path': False}}
                       for target, (name, filename) in mounts.items()]
            services[service] = {'image': IMAGE, 'volumes': volumes}
        return {'services': services}

    @staticmethod
    def mounts(model, name):
        return [{'Source': row['source'], 'Destination': row['target'], 'Type': row['type'], 'RW': False}
                for row in model['services'][name].get('volumes', [])]

    def records(self, model):
        return [{'service': name, 'image_id': 'sha256:fixture', 'repo_digests': [], 'image_reference': IMAGE,
                 'was_running': True, 'releases': releases.verify_mounts(self.root, name, self.mounts(model, name)) or None}
                for name in sorted(model['services'])]

    def test_checkout_and_failed_backup_do_not_change_restarted_build_or_deployment(self):
        releases.stage(self.root, self.model['services'])
        original = self.records(self.model)
        marker = self.root / 'local/current-deployment.json'
        atomic_write(marker, json.dumps({'schema_version': 1, 'services': {
            row['service']: update.deployment_record(A, row) for row in original}}))
        previous_marker = marker.read_bytes()
        candidate = self.checkout('B')
        old_web = Path(self.mounts(self.model, 'anime')[0]['Source'])
        new_web = Path(self.mounts(candidate, 'anime')[0]['Source'])
        gateway = Path(self.mounts(self.model, 'media-gateway')[0]['Source'])
        self.assertNotEqual(new_web, old_web)
        self.assertFalse(new_web.exists())
        self.assertEqual((old_web / 'app.js').read_text(), 'A')

        def restart_then_fail(**kwargs):
            def restart(*args, **kwargs):
                if args[0] == 'start':
                    output = subprocess.check_output([sys.executable, '-B', str(old_web / 'server.py')],
                                                     text=True, timeout=10)
                    self.assertEqual(output.strip(), 'A A')
                    self.assertEqual(gateway.read_text(), 'A')
                    self.assertFalse(new_web.exists())
            with patch.object(backup, 'docker', side_effect=restart), patch.object(backup, 'wait_for_writer') as wait:
                with backup.paused_writer({'container_id': 'old', 'service': 'anime'}, 'fixture'):
                    pass
                wait.assert_called_once_with('old', timeout=240)
            raise ConfigError('Off-device upload failed')

        with self.fake_update(candidate, original) as (compose, capture, inventory):
            capture.side_effect = restart_then_fail
            with self.assertRaisesRegex(ConfigError, 'Update failed'):
                update.apply_update(B, services=['anime'])
            compose.assert_not_called()
            self.assertEqual(marker.read_bytes(), previous_marker)
            self.assertFalse(new_web.exists())
            with self.assertRaisesRegex(ConfigError, 'use ./pi update'):
                update.recreate_services(services=['anime-gateway'])
            compose.assert_not_called()
            capture.side_effect = None
            inventory.side_effect = lambda *a, **kw: self.records(candidate) if compose.called else original
            result = update.apply_update(B, services=['anime'])
            self.assertEqual(result['status'], 'PASS')
            self.assertEqual([call.args[0] for call in compose.call_args_list], ['pull', 'up'])
            self.assertEqual((new_web / 'app.js').read_text(), 'B')
            self.assertEqual((old_web / 'app.js').read_text(), 'A')
            self.assertEqual(json.loads(marker.read_text())['services']['anime']['source_commit'], B)
        # A reviewed rollback uses A's unchanged tree after A's matching data was restored.
        restored = self.checkout('A')
        releases.stage(self.root, restored['services'])
        self.assertEqual(self.records(restored), original)

    @contextmanager
    def fake_update(self, candidate, records):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for attr, value in {'selected_model': candidate, 'load_env': self.env, 'verify_revision': None,
                            'static_validation': None, 'watchtower_inventory': None, 'state_policy': {}}.items():
            stack.enter_context(patch.object(update, attr, return_value=value))
        stack.enter_context(patch.object(update, 'doctor'))
        compose = stack.enter_context(patch.object(update, 'run_compose'))
        capture = stack.enter_context(patch.object(update, 'create_backup', return_value={
            'services': sorted(candidate['services']), 'snapshot_id': 'e' * 64, 'off_device_required': True}))
        inventory = stack.enter_context(patch.object(update, 'inventory', return_value=records))
        with stack:
            yield compose, capture, inventory

    def test_empty_bind_is_safe_only_when_compose_v2_omits_false(self):
        volume = self.model['services']['anime']['volumes'][0]
        volume['bind'] = {}
        with patch('lib.config.docker') as cli:
            cli.return_value.stdout = '2.38.2\n'
            rendered = parse_compose_model(json.dumps(self.model))
            cli.assert_called_once_with('compose', 'version', '--short')
            releases.validate_model(self.root, rendered['services'])
            for version in ('5.5.0', 'unknown', ''):
                with self.subTest(version=version), self.assertRaises(ConfigError):
                    cli.return_value.stdout = version
                    rendered = parse_compose_model(json.dumps(self.model))
                    releases.validate_model(self.root, rendered['services'])

    def test_explicit_or_missing_bind_options_are_never_reinterpreted(self):
        volume = self.model['services']['anime']['volumes'][0]
        with patch('lib.config.docker', side_effect=AssertionError('Unexpected version probe')):
            rendered = parse_compose_model(json.dumps(self.model))
            releases.validate_model(self.root, rendered['services'])
            for override in ({'bind': {'create_host_path': True}}, {'bind': {'create_host_path': 0}},
                             {'bind': {}, 'read_only': False}, {'bind': {}, 'type': 'volume'}):
                with self.subTest(override=override), patch.dict(volume, override), self.assertRaises(ConfigError):
                    rendered = parse_compose_model(json.dumps(self.model))
                    releases.validate_model(self.root, rendered['services'])
            del volume['bind']
            with self.assertRaises(ConfigError):
                releases.validate_model(self.root, parse_compose_model(json.dumps(self.model))['services'])

    def test_staging_rejects_mutable_mount_symlinks_partial_or_altered_content(self):
        app = self.root / 'modules/anime/app'
        (app / '.ignored').write_text('private fixture')
        services = self.model['services']
        self.assertFalse((self.root / 'local/releases').exists())
        releases.validate_model(self.root, services)
        self.assertFalse((self.root / 'local/releases').exists())
        with patch.dict(services['anime']['volumes'][0], read_only=False), self.assertRaises(ConfigError):
            releases.stage(self.root, services)
        with patch.object(releases, 'atomic_write', side_effect=OSError('disk full')), self.assertRaises(OSError):
            releases.stage(self.root, services)
        mounted = Path(self.mounts(self.model, 'anime')[0]['Source'])
        self.assertFalse(mounted.exists())
        releases.stage(self.root, services)
        self.assertFalse((mounted / '.ignored').exists())
        self.assertEqual(mounted.stat().st_mode & 0o777, 0o700)
        self.assertEqual((mounted / 'app.js').stat().st_mode & 0o777, 0o600)
        (mounted / 'app.js').write_text('tampered')
        with self.assertRaisesRegex(ConfigError, 'content hash'):
            releases.stage(self.root, services)
        self.assertEqual((mounted / 'app.js').read_text(), 'tampered')
        with self.assertRaisesRegex(ConfigError, 'content hash'):
            self.records(self.model)
        (mounted / 'app.js').unlink()
        (mounted / 'app.js').symlink_to(app / 'app.js')
        with self.assertRaisesRegex(ConfigError, 'regular files'):
            releases.stage(self.root, services)

    def test_unsafe_parent_and_intermediate_paths_cannot_redirect_private_writes(self):
        for name in ('releases', 'anime-web', 'anime-rpc'):
            with self.subTest(name=name):
                path = self.root / 'local' / name
                destination = self.root / 'empty'
                destination.mkdir(exist_ok=True)
                path.symlink_to(destination)
                with self.assertRaises(ConfigError):
                    if name == 'releases':
                        releases.stage(self.root, self.model['services'])
                    else:
                        service_config.prepare_bind_directories(self.model, self.env)
                self.assertEqual(list(destination.iterdir()), [])
                path.unlink()
        for name, service in (('anime-web', 'anime'), ('anime-rpc', 'anime-bridge')):
            path = self.root / 'local' / name
            bind = {'type': 'bind', 'source': str(path)}
            service_config.prepare_bind_directories({'services': {service: {'volumes': [bind]}}}, self.env)
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)

    def test_enablement_requires_matching_media_and_recreation_expands_all_six_services(self):
        services = self.model['services']
        releases.stage(self.root, services)
        for name in services:
            self.assertEqual(update.update_scope(self.model, [name]), sorted(services))
        media = {name: {'state': []} for name in ('media-vpn', 'media-gateway', 'torrserver')}
        installed = [row for row in self.records(self.model) if row['service'] in media]
        with patch.object(modules, 'metadata_for_services', return_value=media), \
                patch.object(backup, 'inventory', return_value=installed):
            modules._check_media_dependency(self.model, ['anime'], self.env)
            with patch.dict(installed[0], was_running=False), self.assertRaises(ConfigError):
                modules._check_media_dependency(self.model, ['anime'], self.env)
            with self.assertRaisesRegex(ConfigError, 'Installed runtime'):
                modules._check_media_dependency(self.checkout('B'), ['anime'], self.env)

    def test_legacy_backup_accepts_only_the_stopped_original_application(self):
        identifier = 'c' * 64
        data = self.root / 'anime/data'
        data.mkdir(parents=True, mode=0o700)
        self.model['services']['anime']['volumes'].append({'target': '/data', 'type': 'bind', 'source': str(data)})
        details = {'service': 'anime', 'project': 'fixture', 'running': False, 'id': identifier,
                   'image_id': 'sha256:dummy', 'image_reference': IMAGE, 'mounts': [
                       {'Source': str(self.root / 'modules/anime/app'), 'Destination': '/app', 'Type': 'bind', 'RW': False},
                       {'Source': str(self.root / 'modules/media/resolv.conf'), 'Destination': '/etc/resolv.conf',
                        'Type': 'bind', 'RW': False},
                       {'Source': str(data), 'Destination': '/data', 'Type': 'bind', 'RW': True}]}
        policy = {'anime': [{'target': '/data', 'kind': 'essential', 'consistency': 'stop'},
                            {'target': '/web', 'kind': 'cache', 'consistency': 'stop'}]}

        def inspect(action, *args):
            output = {'ps': identifier, 'inspect': json.dumps(details), 'image': '[]'}
            return subprocess.CompletedProcess([], 0, stdout=output[action])

        args = self.model, ['anime'], 'fixture', policy
        with patch.object(backup, 'docker', side_effect=inspect):
            with self.assertRaisesRegex(ConfigError, 'legacy'):
                backup.inventory(*args)
            records = backup.inventory(*args, legacy_media=True)
            self.assertFalse(records[0]['was_running'])
            self.assertEqual([m['target'] for m in records[0]['mounts']], ['/data'])
            with patch.dict(details, running=True), self.assertRaisesRegex(ConfigError, 'stopped'):
                backup.inventory(*args, legacy_media=True)
            with patch.dict(details['mounts'][0], RW=True), self.assertRaisesRegex(ConfigError, 'original mounts'):
                backup.inventory(*args, legacy_media=True)

    def test_legacy_update_captures_only_original_containers_before_staging_expanded_scope(self):
        previous = sorted(set(self.model['services']) - {'anime-bridge', 'anime-gateway'})
        old = [{'service': name, 'was_running': False, 'image_id': 'old', 'image_reference': IMAGE,
                'repo_digests': []} for name in previous]
        with self.fake_update(self.model, old) as (compose, capture, inventory), \
                patch.object(update, 'docker', return_value=subprocess.CompletedProcess([], 0, stdout='')), \
                patch.object(modules, 'selected', return_value=['media', 'anime']), \
                patch.object(modules, 'resolve', return_value=['media']), \
                patch.object(modules, 'metadata_for_services', return_value=['media-vpn', 'media-gateway', 'torrserver']):
            capture.return_value['services'] = previous
            inventory.side_effect = lambda *a, **kw: old if kw.get('legacy_media') else self.records(self.model)
            capture.side_effect = ConfigError('snapshot unavailable')
            kwargs = {'module': 'media', 'previous_revision': A, 'migrate_stopped_media': True}
            with self.assertRaises(ConfigError):
                update.apply_update(B, **kwargs)
            self.assertFalse((self.root / 'local/releases').exists())
            compose.assert_not_called()
            capture.side_effect = None
            update.apply_update(B, **kwargs)
            self.assertEqual(capture.call_args.kwargs['services'], previous)
            self.assertTrue(capture.call_args.kwargs['legacy_media'])
            self.assertEqual(list(compose.call_args.args[-6:]), sorted(self.model['services']))
            self.assertEqual(set(update.deployment_state()['services']), set(self.model['services']))

    def test_retained_enrolled_gateway_cannot_republish_a_missing_or_empty_library(self):
        data = self.root / 'anime/data'
        data.mkdir(parents=True, mode=0o700)
        services = self.model['services']
        services['anime-gateway']['depends_on'] = {'anime': {'condition': 'service_healthy'}}
        services['anime']['network_mode'] = 'none'
        releases.stage(self.root, services)
        metadata = {'anime': {'state': [{'target': '/data', 'kind': 'essential'}]}, 'anime-gateway': {'state': []}}
        records = [dict(row, was_running=False, mounts=[{'kind': 'essential', 'type': 'bind', 'source': str(data)}]
                        if row['service'] == 'anime' else [])
                   for row in self.records(self.model) if row['service'] in metadata]
        args = self.model, [], sorted(metadata), metadata, self.env
        with patch('access.enrolled_services', return_value={'anime-gateway'}), \
                patch('access.check_unpublished') as routes, patch.object(modules, 'run_compose') as compose, \
                patch.object(backup, 'inventory', return_value=records) as inspected:
            compose.return_value.stdout = 'anime-gateway'
            with self.assertRaisesRegex(ConfigError, 'no retained container'):
                modules._check_reenable(*args)
            inspected.assert_not_called()
            compose.return_value.stdout = 'anime-gateway anime'
            (data / 'unrelated').touch()
            with self.assertRaisesRegex(ConfigError, 'Enrolled Anime library'):
                modules._check_reenable(*args)
            routes.assert_not_called()
            atomic_write(data / 'owner.json', '{}')
            self.assertEqual(modules._check_reenable(*args), sorted(metadata))
            routes.assert_called_once()

    def test_nested_mount_cannot_override_a_pinned_file(self):
        releases.stage(self.root, self.model['services'])
        extra = {'Source': str(self.root / 'modules/anime/app/server.py'), 'Destination': '/app/server.py',
                 'Type': 'bind', 'RW': False}
        with self.assertRaisesRegex(ConfigError, 'Nested mounts'):
            releases.verify_mounts(self.root, 'anime', [*self.mounts(self.model, 'anime'), extra])

    def test_disabled_bridge_can_recover_an_absent_socket_directory(self):
        service = 'anime-bridge'
        socket_dir = self.root / 'local/anime-rpc'
        services = {service: self.model['services'][service]}
        releases.stage(self.root, services)
        mounts = self.mounts(self.model, service)
        mounts.append({'Source': str(socket_dir), 'Destination': '/rpc', 'Type': 'bind', 'RW': True})
        services[service]['volumes'].append({'type': 'bind', 'source': str(socket_dir), 'target': '/rpc'})
        details = {'service': service, 'project': 'fixture', 'running': False, 'id': 'c' * 64,
                   'image_id': 'sha256:dummy', 'image_reference': IMAGE, 'mounts': mounts}
        policy = {service: [{'target': '/rpc', 'kind': 'cache', 'consistency': 'stop'}]}
        responses = [subprocess.CompletedProcess([], 0, stdout=out) for out in
                     (details['id'], json.dumps(details), '[]')]
        with patch.object(backup, 'docker', side_effect=responses):
            records = backup.inventory(self.model, [service], 'fixture', policy)
        releases.require_matching(self.root, services, records)
        self.assertFalse(socket_dir.exists())
        service_config.prepare_bind_directories({'services': services}, self.env)
        self.assertEqual(socket_dir.stat().st_mode & 0o777, 0o700)

    def test_failed_readiness_cannot_backup_candidate_data_as_the_previous_commit(self):
        releases.stage(self.root, self.model['services'])
        old = self.records(self.model)
        marker = self.root / 'local/current-deployment.json'
        atomic_write(marker, json.dumps({'schema_version': 1, 'services': {
            row['service']: update.deployment_record(A, row) for row in old}}))
        candidate = self.checkout('B')
        with self.fake_update(candidate, old) as (compose, capture, inventory):
            inventory.side_effect = lambda *a, **kw: self.records(candidate) if compose.called else old
            with patch.object(update, 'doctor', side_effect=ConfigError('timeout')), self.assertRaises(ConfigError):
                update.apply_update(B, services=['anime'])
            pending = self.root / 'local/last-update.json'
            failed = pending.read_bytes()
            self.assertEqual(json.loads(failed)['phase'], 'readiness')
            self.assertEqual(update.deployment_state()['services']['anime']['source_commit'], A)
            with self.assertRaisesRegex(ConfigError, 'reconcile'):
                update.apply_update(B, services=['media-vpn'])
            with self.assertRaisesRegex(ConfigError, 'reconcile'):
                update.recreate_services(services=['anime'])
            self.assertEqual(failed, pending.read_bytes())
            capture.assert_called_once()
            self.assertEqual(update.reconcile_update()['status'], 'PASS')
            self.assertEqual(update.deployment_state()['services']['anime']['source_commit'], B)
