"""Module operations run in temporary repositories with command stubs."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'scripts'))
import access
import backup
import modules
import service_config
from lib import config


class ModuleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='pi modules test ')
        self.root = Path(self.temp.name)
        (self.root / 'modules').mkdir()
        (self.root / 'local').mkdir()
        (self.root / '.env').write_text('COMPOSE_PROJECT_NAME=test-pi\n')
        (self.root / '.env').chmod(0o600)
        self.write_selection([])
        self.core = {'pihole': {}, 'tailscale': {}, 'homer': {}}
        (self.root / 'docker-compose.yaml').write_text(json.dumps({'services': {name: {'image': 'busybox:1.37'} for name in self.core}}))
        self.models = {}
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(patch.stopall)
        patch.object(modules, 'ROOT', self.root).start()
        patch.object(config, 'ROOT', self.root).start()
        patch.object(access, 'ROOT', self.root).start()
        patch.object(access, 'ts_container', return_value='a' * 64).start()
        patch.object(access, 'docker', return_value=SimpleNamespace(stdout='{}')).start()
        patch.object(backup, 'ROOT', self.root).start()
        patch.object(service_config, 'ROOT', self.root).start()
        patch.object(modules, 'reject_root').start()
        patch.object(modules, 'load_env', return_value={'COMPOSE_PROJECT_NAME': 'test-pi'}).start()

    def write_selection(self, values):
        (self.root / 'local/selection.json').write_text(json.dumps({'schema_version': 1, 'modules': values}))

    def add_module(self, name, port=18080, requires=None, secret=None, service=None):
        service = service or name
        path = self.root / 'modules' / name
        path.mkdir()
        data = {'schema_version': 1, 'id': name, 'description': 'Test module', 'services': [service],
                'requires': requires or [], 'secrets': [secret] if secret else [],
                'access': [{'service': service, 'title': name, 'https_port': port + 1000, 'scheme': 'http', 'path': '/', 'auth': 'application account'}],
                'state': [{'service': service, 'target': '/data', 'kind': 'essential', 'consistency': 'stop'}]}
        (path / 'module.json').write_text(json.dumps(data))
        model = {'services': {service: {'image': 'busybox:1.37', 'ports': [{'host_ip': '127.0.0.1', 'published': str(port), 'target': 80, 'protocol': 'tcp'}],
                                               'volumes': [{'type': 'bind', 'source': str(self.root / name / 'data'), 'target': '/data'}]}}}
        (path / 'compose.yaml').write_text(json.dumps(model))
        self.models[name] = model
        return data

    def render(self, files, consistency=True):
        result = {'services': {}}
        for path in files:
            if path == self.root / 'docker-compose.yaml':
                result['services'].update(self.core)
            else:
                result['services'].update(self.models[path.parent.name]['services'])
        return result

    def patch_render(self):
        return patch.object(modules, '_model', side_effect=self.render)

    def test_dependency_order_missing_and_cycles(self):
        self.add_module('reader', requires=['database'])
        with self.assertRaisesRegex(config.ConfigError, 'missing dependency'):
            modules.resolve(['reader'])
        self.add_module('database', port=18081)
        self.assertEqual(modules.resolve(['reader']), ['database', 'reader'])
        data = json.loads((self.root / 'modules/database/module.json').read_text())
        data['requires'] = ['reader']
        (self.root / 'modules/database/module.json').write_text(json.dumps(data))
        with self.assertRaisesRegex(config.ConfigError, 'cycle'):
            modules.resolve(['reader'])

    def test_unknown_hook_and_symlink_rejected(self):
        data = self.add_module('reader')
        data['install_hook'] = 'curl bad | sh'
        (self.root / 'modules/reader/module.json').write_text(json.dumps(data))
        with self.assertRaisesRegex(config.ConfigError, 'hooks'):
            modules.catalog()
        (self.root / 'modules/reader/module.json').unlink()
        (self.root / 'modules/reader/module.json').symlink_to(self.root / '.env')
        with self.assertRaisesRegex(config.ConfigError, 'regular'):
            modules.catalog()

    def test_only_selected_secrets_required(self):
        self.add_module('reader', secret='READER_PASSWORD')
        self.add_module('health', port=18081)
        with self.patch_render():
            modules.validate(['health'])
            with self.assertRaisesRegex(config.ConfigError, 'missing required private'):
                modules.validate(['reader'])

    def test_silent_compose_service_merge_refused(self):
        self.add_module('reader', service='pihole')
        with self.patch_render():
            with self.assertRaisesRegex(config.ConfigError, 'Duplicate service ownership'):
                modules.validate(['reader'])

    def test_hidden_service_not_declared_in_metadata_refused(self):
        self.add_module('reader')
        self.models['reader']['services']['surprise'] = {}
        with self.patch_render():
            with self.assertRaisesRegex(config.ConfigError, 'ownership differs'):
                modules.validate(['reader'])

    def test_published_port_and_route_conflicts_refused(self):
        self.add_module('reader')
        self.add_module('health')
        with self.patch_render():
            with self.assertRaisesRegex(config.ConfigError, 'Conflicting published'):
                modules.validate(['reader', 'health'])
        self.models['health']['services']['health']['ports'][0]['published'] = '18081'
        with self.patch_render():
            with self.assertRaisesRegex(config.ConfigError, 'Conflicting HTTPS'):
                modules.validate(['reader', 'health'])

    def test_candidate_cannot_broaden_dns_without_review_acknowledgment(self):
        self.core['pihole'] = {'environment': {'FTLCONF_dns_listeningMode': 'all'}}
        with self.patch_render(), patch.object(modules, 'load_env', return_value={'PIHOLE_LISTENING_MODE': 'all'}):
            with self.assertRaisesRegex(config.ConfigError, 'ACK_REMOTE_DNS'):
                modules.validate([])
        with self.patch_render(), patch.object(modules, 'load_env', return_value={'PIHOLE_LISTENING_MODE': 'all', 'ACK_REMOTE_DNS': 'yes'}):
            modules.validate([])
        with self.patch_render(), patch.object(modules, 'load_env', return_value={}):
            with self.assertRaisesRegex(config.ConfigError, 'differs from'):
                modules.validate([])

    def test_nonloopback_only_explicit_rfc1918_acknowledgment(self):
        self.add_module('reader')
        self.models['reader']['services']['reader']['ports'][0].pop('host_ip')
        with self.patch_render(), self.assertRaisesRegex(config.ConfigError, 'explicit loopback'):
            modules.validate(['reader'])
        self.models['reader']['services']['reader']['ports'][0]['host_ip'] = '0.0.0.0'
        with self.patch_render(), self.assertRaisesRegex(config.ConfigError, 'loopback'):
            modules.validate(['reader'])
        self.models['reader']['services']['reader']['ports'][0]['host_ip'] = '192.168.22.9'
        with self.patch_render(), patch.object(modules, 'load_env', return_value={'ADMIN_BIND_IP': '192.168.22.9', 'ACK_LAN_ADMIN': 'yes'}):
            modules.validate(['reader'])
        self.assertFalse(modules._listener_host('169.254.1.1', {'ADMIN_BIND_IP': '169.254.1.1', 'ACK_LAN_ADMIN': 'yes'}))

    def test_unclassified_state_and_missing_filesystem_refused(self):
        self.add_module('reader')
        self.models['reader']['services']['reader']['volumes'].append({'type': 'volume', 'source': 'forgotten', 'target': '/forgotten'})
        with self.patch_render(), self.assertRaisesRegex(config.ConfigError, 'classify every writable'):
            modules.validate(['reader'])
        self.models['reader']['services']['reader']['volumes'].pop()
        missing = self.root / 'missing-disk'
        self.models['reader']['services']['reader']['volumes'][0]['source'] = str(missing / 'reader')
        (self.root / 'local/storage.json').write_text(json.dumps({'mounts': [{'path': str(missing)}]}))
        with self.patch_render(), self.assertRaisesRegex(config.ConfigError, 'not mounted'):
            modules.validate(['reader'])
        self.assertFalse(missing.exists())

    def test_absent_external_state_is_not_created_by_enable(self):
        self.add_module('reader')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'not-provisioned'
            self.models['reader']['services']['reader']['volumes'][0]['source'] = str(source)
            with self.patch_render(), self.assertRaisesRegex(config.ConfigError, 'external state bind source is absent'):
                modules.validate(['reader'])
            self.assertFalse(source.exists())

    def test_existing_external_directory_requires_verified_covering_mount(self):
        self.add_module('reader')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            self.models['reader']['services']['reader']['volumes'][0]['source'] = str(source)
            with self.patch_render(), self.assertRaisesRegex(config.ConfigError, 'covering expected filesystem'):
                modules.validate(['reader'])
            (self.root / 'local/storage.json').write_text(json.dumps({'mounts': [{'path': str(source), 'device': source.stat().st_dev}]}))
            with self.patch_render(), patch.object(modules.os.path, 'ismount', return_value=False), self.assertRaisesRegex(config.ConfigError, 'not mounted'):
                modules.validate(['reader'])
            with self.patch_render(), patch.object(modules.os.path, 'ismount', return_value=True):
                modules.validate(['reader'])
            (self.root / 'local/storage.json').write_text(json.dumps({'mounts': [{'path': str(source), 'device': source.stat().st_dev + 1}]}))
            with self.patch_render(), patch.object(modules.os.path, 'ismount', return_value=True), self.assertRaisesRegex(config.ConfigError, 'different device identity'):
                modules.validate(['reader'])

    def test_inside_checkout_symlink_escape_requires_external_storage_evidence(self):
        self.add_module('reader')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / 'data').mkdir()
            (self.root / 'reader').symlink_to(source, target_is_directory=True)
            with self.patch_render(), self.assertRaisesRegex(config.ConfigError, 'covering expected filesystem'):
                modules.validate(['reader'])

    def test_unused_external_marker_and_system_readonly_mount_do_not_block_selection(self):
        self.add_module('reader')
        absent = self.root / 'disabled-module-disk'
        (self.root / 'local/storage.json').write_text(json.dumps({'mounts': [{'path': str(absent)}]}))
        self.core['tailscale'] = {'volumes': [{'type': 'bind', 'source': '/dev/net/tun', 'target': '/dev/net/tun'}]}
        self.core['homer'] = {'volumes': [{'type': 'bind', 'source': '/host-only-not-mounted', 'target': '/host', 'read_only': True}]}
        with self.patch_render():
            modules.validate(['reader'])
        self.assertFalse(absent.exists())

    def test_plan_includes_direct_and_deploy_resource_configuration(self):
        self.add_module('reader')
        self.models['reader']['services']['reader'].update(mem_limit='3g', cpus=2, shm_size='1g', deploy={'resources': {'reservations': {'memory': '128m'}}})
        with self.patch_render():
            result = modules.plan(enable='reader')
        self.assertEqual(result['resources']['reader'], {'mem_limit': '3g', 'cpus': 2, 'shm_size': '1g', 'deploy': {'reservations': {'memory': '128m'}}})

    def test_socket_conflict_before_change(self):
        with socket.socket() as occupied:
            occupied.bind(('127.0.0.1', 0))
            port = occupied.getsockname()[1]
            self.add_module('reader', port=port)
            # Keep the HTTPS intent inside range even if the ephemeral port is high.
            metadata = json.loads((self.root / 'modules/reader/module.json').read_text())
            metadata['access'][0]['https_port'] = 8450
            (self.root / 'modules/reader/module.json').write_text(json.dumps(metadata))
            with self.patch_render(), self.assertRaisesRegex(config.ConfigError, 'occupied'):
                modules.validate(['reader'], probe_services=['reader'])
        self.assertEqual(modules.selected(), [])

    def test_dryrun_never_locks_calls_docker_or_writes(self):
        self.add_module('reader')
        original = (self.root / 'local/selection.json').read_bytes()
        with patch.object(modules, 'run_compose') as runner, patch.object(modules, 'command_lock') as lock:
            result = modules.change(enable='reader', dry_run=True)
        runner.assert_not_called()
        lock.assert_not_called()
        self.assertEqual(result['modules'], ['reader'])
        self.assertEqual((self.root / 'local/selection.json').read_bytes(), original)

    def test_previews_show_the_actual_delta_and_carry_scope_into_the_plan(self):
        self.add_module('player', service='queue')
        self.add_module('library', service='reader', requires=['player'], port=18081)
        with self.patch_render():
            for current, action, expected in [
                    ([], 'enable', ['queue', 'reader']),
                    (['player'], 'enable', ['reader']),
                    (['player', 'library'], 'disable', ['reader']),
                    (['player'], 'disable', [])]:
                with self.subTest(current=current, action=action):
                    self.write_selection(current)
                    request = {action: 'library'}
                    preview = modules.change(**request, dry_run=True)
                    plan = modules.plan(**request)
                    self.assertEqual(preview['service_changes'], plan['service_changes'])
                    self.assertEqual(plan['service_changes'][action], expected)
                    self.assertEqual(set(modules.selected()), set(current))
                    if expected:
                        self.assertIn(f'./pi plan --{action} library', preview['next_action'])
                    else:
                        self.assertIn('already matches', preview['next_action'])

        self.write_selection(['player', 'library'])
        with self.assertRaisesRegex(config.ConfigError, 'dependency of library.*plan --disable library'):
            modules.change(disable='player', dry_run=True)

    def test_backup_resolves_selected_dependencies_without_overriding_explicit_services(self):
        self.add_module('player', service='queue')
        self.add_module('library', service='reader', requires=['player'], port=18081)
        self.write_selection(['library'])
        with patch.object(backup, 'command_lock'), patch.object(backup, 'reject_root'), \
                patch.object(backup, 'create_backup', return_value={}) as capture, patch('builtins.print'):
            for args, expected in [
                    ([], None), (['library'], ['queue', 'reader']), (['player'], ['queue']),
                    (['--services', 'reader'], ['reader'])]:
                capture.reset_mock()
                self.assertEqual(backup.main([*args, '--json']), 0)
                capture.assert_called_once_with(expected, False, False)
            self.write_selection(['player'])
            capture.reset_mock()
            for args in (['library'], ['core'], ['--services', 'queue', '--services', 'homer']):
                self.assertEqual(backup.main([*args, '--json']), 1)
            capture.assert_not_called()

    def test_catalog_is_independent_of_local_state(self):
        self.add_module('reader', secret='READER_PASSWORD')
        with patch.object(modules, 'selected') as selected, patch.object(modules, 'load_env') as env, \
                patch.object(modules, 'run_compose') as runner, patch.object(modules, 'command_lock') as lock, \
                patch('builtins.print') as output:
            self.assertEqual(modules.main(['modules', '--catalog']), 0)
        for operation in (selected, env, runner, lock):
            operation.assert_not_called()
        self.assertEqual(json.loads(output.call_args.args[0]), [
            {'id': 'reader', 'description': 'Test module', 'requires': [], 'guide': 'modules/reader/README.md'}])
        with patch('builtins.print') as output:
            self.assertEqual(modules.main(['modules']), 0)
        self.assertFalse(json.loads(output.call_args.args[0])[0]['enabled'])

    def test_stale_ownership_and_engine_version_block_enable_before_start(self):
        self.add_module('reader')
        with patch.object(modules, 'run_compose') as compose, patch.object(modules, '_routes') as routes, \
                patch('service_config.check_docker_versions', side_effect=config.ConfigError('Old engine')) as version:
            with self.assertRaisesRegex(config.ConfigError, 'Old engine'):
                modules.change(enable='reader')
            with patch('access.owned_routes', return_value=[{'service': 'reader'}]):
                with self.assertRaisesRegex(config.ConfigError, 'still owns'):
                    modules.change(enable='reader')
            version.assert_called_once_with()
            compose.assert_not_called()
            routes.assert_not_called()
            self.assertEqual(modules.selected(), [])

    def test_stale_enrollment_cannot_publish_an_empty_replacement(self):
        self.add_module('reader')
        config.atomic_write(self.root / 'local/access-enrollment.json', '{"services": ["reader"]}')
        with self.patch_render(), patch('service_config.check_docker_versions'), \
                patch.object(modules, 'run_compose', return_value=SimpleNamespace(stdout='')) as compose, \
                patch.object(access, 'docker') as docker, patch.object(backup, 'docker') as inspect:
            with self.assertRaisesRegex(config.ConfigError, 'no retained container'):
                modules.change(enable='reader')
        self.assertFalse((self.root / 'reader/data').exists())
        self.assertEqual(modules.selected(), [])
        self.assertTrue(all(call.args[0] == 'ps' for call in compose.call_args_list))
        docker.assert_not_called()
        inspect.assert_not_called()

    def test_fresh_enable_allows_empty_state_and_keeps_route_pending(self):
        self.add_module('reader')
        data = self.root / 'reader/data'
        with self.patch_render(), patch('service_config.check_docker_versions'), \
                patch.object(modules, 'run_compose', return_value=SimpleNamespace(stdout='')), \
                patch.object(modules, '_readiness'), patch.object(access, 'docker', return_value=SimpleNamespace(stdout='{}')) as serve, \
                patch.object(backup, 'docker') as inventory:
            result = modules.change(enable='reader')
        self.assertTrue(data.is_dir())
        self.assertEqual(result['status'], 'NEEDS_CONFIGURATION')
        self.assertEqual(modules.selected(), ['reader'])
        serve.assert_called_once_with('exec', 'a' * 64, 'tailscale', 'serve', 'status', '--json')
        inventory.assert_not_called()

    def test_listener_blocks_activation_even_without_a_configured_hostname(self):
        self.add_module('reader')
        config_before = {'Web': {'unowned.fixture.ts.net:19080': {}}, 'TCP': {'19080': {'HTTPS': True}}}
        with self.patch_render(), patch('service_config.check_docker_versions'), \
                patch.object(modules, 'run_compose', return_value=SimpleNamespace(stdout='')) as commands, \
                patch.object(access, '_serve_status', return_value=config_before):
            with self.assertRaisesRegex(config.ConfigError, 'unrelated hostname'):
                modules.change(enable='reader')
        self.assertTrue(all(call.args[0] == 'ps' for call in commands.call_args_list))
        self.assertFalse((self.root / 'reader/data').exists())
        self.assertEqual(modules.selected(), [])

    def test_existing_essential_state_without_container_requires_review(self):
        self.add_module('reader')
        data = self.root / 'reader/data'
        data.mkdir(parents=True)
        (data / 'original').write_text('private-value')
        with self.patch_render(), patch('service_config.check_docker_versions'), \
                patch.object(modules, 'run_compose', return_value=SimpleNamespace(stdout='')) as compose, \
                patch.object(modules, 'docker', return_value=SimpleNamespace(stdout='test-pi_reader_data')) as volumes:
            with self.assertRaisesRegex(config.ConfigError, 'without a retained container'):
                modules.change(enable='reader')
            volumes.assert_not_called()
            self.models['reader']['services']['reader']['volumes'] = [
                {'source': 'reader_data', 'target': '/data', 'type': 'volume'}]
            with self.assertRaisesRegex(config.ConfigError, 'without a retained container'):
                modules.change(enable='reader')
            volumes.assert_called_once_with('volume', 'ls', '--filter', 'name=test-pi_reader_data', '--format', '{{.Name}}')
        self.assertTrue(all(call.args[0] == 'ps' for call in compose.call_args_list))
        self.assertEqual(modules.selected(), [])
        self.assertEqual((data / 'original').read_text(), 'private-value')

    def test_reusable_cache_alone_does_not_block_first_start(self):
        data = self.add_module('reader')
        data['state'][0].update(kind='cache', reason='rebuildable')
        (self.root / 'modules/reader/module.json').write_text(json.dumps(data))
        path = self.root / 'reader/data'
        path.mkdir(parents=True)
        (path / 'rebuilt.cache').write_text('fixture')
        with self.patch_render(), patch('service_config.check_docker_versions'), \
                patch.object(modules, 'run_compose', return_value=SimpleNamespace(stdout='')), \
                patch.object(modules, '_readiness'), patch.object(access, 'docker', return_value=SimpleNamespace(stdout='{}')) as serve:
            self.assertEqual(modules.change(enable='reader')['modules'], ['reader'])
        serve.assert_called_once_with('exec', 'a' * 64, 'tailscale', 'serve', 'status', '--json')

    def retained(self):
        self.add_module('reader')
        image = 'reader:1@sha256:' + 'a' * 64
        self.models['reader']['services']['reader']['image'] = image
        data = self.root / 'reader/data'
        data.mkdir(parents=True)
        (data / 'document').write_text('private-value')
        self.container = {'id': 'b' * 64, 'image_reference': image, 'image_id': 'sha256:' + 'c' * 64,
                          'service': 'reader', 'project': 'test-pi', 'running': False, 'mounts': [
                              {'RW': True, 'Type': 'bind', 'Source': str(data), 'Destination': '/data'}]}
        def docker(*args):
            if args[0] == 'ps':
                return SimpleNamespace(stdout='b' * 12)
            if args[0] == 'inspect':
                return SimpleNamespace(stdout=json.dumps(self.container))
            self.assertEqual(args[:2], ('image', 'inspect'))
            return SimpleNamespace(stdout='[]')
        def compose(*args, **kwargs):
            retained = args[:3] == ('ps', '--all', '--services')
            return SimpleNamespace(stdout='reader' if retained else '')
        self.patch_render().start()
        patch('service_config.check_docker_versions').start()
        patch.object(backup, 'docker', side_effect=docker).start()
        patch.object(modules, '_readiness').start()
        self.compose = patch.object(modules, 'run_compose', side_effect=compose).start()
        return data

    def test_retained_app_requires_the_same_image_and_storage_before_start(self):
        data = self.retained()
        old = self.container['image_reference']
        self.container['image_reference'] = 'reader:2@sha256:' + 'd' * 64
        with self.assertRaisesRegex(config.ConfigError, 'retained image'):
            modules.change(enable='reader')
        self.container['image_reference'] = old
        self.container['mounts'][0]['Source'] = str(self.root / 'elsewhere')
        with self.assertRaisesRegex(config.ConfigError, 'bind source differs'):
            modules.change(enable='reader')
        self.container['mounts'][0]['Source'] = str(data)
        self.container['running'] = True
        with self.assertRaisesRegex(config.ConfigError, 'already running'):
            modules.change(enable='reader')
        self.container['running'] = False
        self.assertEqual(modules.selected(), [])
        self.assertTrue(all(call.args[0] == 'ps' for call in self.compose.call_args_list))
        self.assertEqual(modules.change(enable='reader')['modules'], ['reader'])
        self.assertEqual((data / 'document').read_text(), 'private-value')

    def test_retained_named_volume_drift_prevents_start(self):
        self.retained()
        self.models['reader']['services']['reader']['volumes'] = [
            {'source': 'reader_data', 'target': '/data', 'type': 'volume'}]
        self.container['mounts'][0].update(Type='volume', Name='wrong_reader_data')
        with self.assertRaisesRegex(config.ConfigError, 'named-volume identity'):
            modules.change(enable='reader')
        self.assertTrue(all(call.args[0] == 'ps' for call in self.compose.call_args_list))
        self.assertEqual(modules.selected(), [])

    def test_retained_app_with_empty_or_missing_data_never_reuses_enrollment(self):
        data = self.retained()
        config.atomic_write(self.root / 'local/access-enrollment.json', '{"services":["reader"]}')
        (data / 'document').unlink()
        with self.assertRaisesRegex(config.ConfigError, 'empty state'):
            modules.change(enable='reader')
        data.rmdir()
        with self.assertRaisesRegex(config.ConfigError, 'bind source is absent'):
            modules.change(enable='reader')
        self.assertFalse(data.exists())
        self.assertTrue(all(call.args[0] == 'ps' for call in self.compose.call_args_list))

    def test_nonempty_secondary_mount_does_not_mask_lost_enrolled_state(self):
        data = self.retained()
        config.atomic_write(self.root / 'local/access-enrollment.json', '{"services":["reader"]}')
        (data / 'document').unlink()
        extra = self.root / 'reader/extensions'
        extra.mkdir()
        (extra / 'example').touch()
        self.models['reader']['services']['reader']['volumes'].append(
            {'type': 'bind', 'source': str(extra), 'target': '/extensions'})
        self.container['mounts'].append({'RW': True, 'Type': 'bind', 'Source': str(extra), 'Destination': '/extensions'})
        path = self.root / 'modules/reader/module.json'
        meta = json.loads(path.read_text())
        meta['state'].append({**meta['state'][0], 'target': '/extensions'})
        path.write_text(json.dumps(meta))
        with self.assertRaisesRegex(config.ConfigError, 'empty state'):
            modules.change(enable='reader')
        self.assertTrue(all(call.args[0] == 'ps' for call in self.compose.call_args_list))

    def test_partial_route_error_is_reported_and_new_backend_stopped(self):
        self.retained()
        with patch.object(modules, '_routes', side_effect=access.PartialRouteError('private-value')), \
                self.assertRaisesRegex(config.ConfigError, 'Verify service state, Serve listeners') as error:
            modules.change(enable='reader')
        self.assertNotIn('private-value', str(error.exception))
        self.assertEqual(self.compose.call_args.args, ('stop', 'reader'))
        self.assertEqual(modules.selected(), [])

    def test_failed_ownership_save_undoes_verified_listener_and_restores_selection(self):
        self.retained()
        host = 'pi.fixture.ts.net'
        env = {'COMPOSE_PROJECT_NAME': 'test-pi', 'TAILNET_HOSTNAME': host}
        config.atomic_write(self.root / 'local/access-enrollment.json', '{"services":["reader"]}')
        self.core['pihole'] = {'environment': {'FTLCONF_webserver_port': '127.0.0.1:8081', 'FTLCONF_dns_listeningMode': 'local'}}
        self.core['homer'] = {'ports': [{'host_ip': '127.0.0.1', 'published': '8080'}]}
        state = {}
        mutations = []
        def serve(*args):
            if args[3:] == ('status', '--json'):
                return SimpleNamespace(stdout=json.dumps({'BackendState': 'Running', 'Self': {'DNSName': host}}))
            if args[3:] == ('serve', 'status', '--json'):
                return SimpleNamespace(stdout=json.dumps(state))
            self.assertIn('--https=19080', args)
            if '--bg' in args:
                mutations.append('publish')
                state.update({'TCP': {'19080': {'HTTPS': True}},
                              'Web': {f'{host}:19080': {'Handlers': {'/': {'Proxy': args[-1]}}}}})
            else:
                self.assertEqual(args[-1], 'off')
                mutations.append('remove')
                state.clear()
            return SimpleNamespace(stdout='')
        with patch.object(modules, 'load_env', return_value=env), patch.object(access, 'load_env', return_value=env), \
                patch.object(access, 'run_compose', return_value=SimpleNamespace(stdout=json.dumps(self.models['reader']))), \
                patch.object(access, 'ts_container', return_value='a' * 64), patch.object(access, 'verify_sources'), \
                patch.object(access, 'docker', side_effect=serve), patch.object(access, 'atomic_write', side_effect=OSError('private-value')), \
                self.assertRaisesRegex(config.ConfigError, 'Changes may be partial'):
            modules.change(enable='reader')
        self.assertEqual(mutations, ['publish', 'remove'])
        self.assertEqual(state, {})
        self.assertEqual(self.compose.call_args.args, ('stop', 'reader'))
        self.assertEqual(modules.selected(), [])
        self.assertFalse((self.root / 'local/routes-owned.json').exists())

    def test_readiness_failure_restores_selection_and_stops_only_new(self):
        self.add_module('reader')
        original = (self.root / 'local/selection.json').read_bytes()
        calls = []
        def runner(*args, **kwargs):
            calls.append((args, kwargs))
            return SimpleNamespace(stdout='')
        with patch('service_config.check_docker_versions'), patch.object(modules, 'validate'), patch.object(modules, 'run_compose', side_effect=runner), patch.object(modules, '_readiness', side_effect=config.ConfigError('not ready')):
            with self.assertRaisesRegex(config.ConfigError, 'previous selection restored'):
                modules.change(enable='reader')
        self.assertEqual((self.root / 'local/selection.json').read_bytes(), original)
        starts = [args for args, _ in calls if args[0] == 'up']
        stops = [args for args, _ in calls if args[0] == 'stop']
        self.assertEqual(starts, [('up', '-d', '--no-deps', '--pull', 'never', 'reader')])
        self.assertEqual(stops, [('stop', 'reader')])

    def test_disable_uses_previous_model_and_keeps_data(self):
        self.add_module('reader')
        self.write_selection(['reader'])
        data = self.root / 'reader/data'
        data.mkdir(parents=True)
        (data / 'history').write_text('keep me')
        calls = []
        def runner(*args, **kwargs):
            calls.append((args, kwargs))
            return SimpleNamespace(stdout='')
        with patch.object(modules, 'validate'), patch.object(modules, 'run_compose', side_effect=runner), patch.object(modules, '_routes', return_value='NEEDS_CONFIGURATION'):
            modules.change(disable='reader')
        self.assertEqual(modules.selected(), [])
        stopped = [(args, kwargs) for args, kwargs in calls if args[0] == 'stop']
        self.assertEqual(stopped[0][0], ('stop', 'reader'))
        self.assertIn(self.root / 'modules/reader/compose.yaml', stopped[0][1]['files'])
        self.assertEqual((data / 'history').read_text(), 'keep me')
        self.assertFalse(any(args[0] in ('rm', 'down') for args, _ in calls))

    def test_disable_dependency_refused(self):
        self.add_module('reader', requires=['database'])
        self.add_module('database', port=18081)
        self.write_selection(['reader', 'database'])
        with self.assertRaisesRegex(config.ConfigError, 'dependency'):
            modules.change(disable='database', dry_run=True)

    def test_failed_disable_does_not_start_previously_stopped_services(self):
        self.add_module('reader')
        self.write_selection(['reader'])
        calls = []
        def runner(*args, **kwargs):
            calls.append(args)
            if args[0] == 'stop':
                raise config.ConfigError('stop failed')
            return SimpleNamespace(stdout='')
        with patch.object(modules, 'validate'), patch.object(modules, 'run_compose', side_effect=runner), patch.object(modules, '_routes', return_value='NEEDS_CONFIGURATION'):
            with self.assertRaises(config.ConfigError):
                modules.change(disable='reader')
        self.assertEqual(modules.selected(), ['reader'])
        self.assertFalse(any(args[0] == 'start' for args in calls))

    def test_failed_disable_without_prior_routes_never_publishes(self):
        self.add_module('reader')
        self.write_selection(['reader'])
        config.atomic_write(self.root / 'local/access-enrollment.json', '{"services":["reader"]}')
        def compose(*args, **kwargs):
            if args[0] == 'stop':
                raise config.ConfigError('stop failed')
            return SimpleNamespace(stdout='reader' if '--status' in args else '')
        with self.patch_render(), patch.object(modules, 'run_compose', side_effect=compose) as run, \
                patch.object(access, 'load_env', return_value={'TAILNET_HOSTNAME': 'pi.fixture.ts.net'}), \
                patch.object(access, 'run_compose') as read, patch.object(access, 'docker') as docker, \
                self.assertRaisesRegex(config.ConfigError, 'previous selection restored'):
            modules.change(disable='reader')
        self.assertEqual(run.call_args.args, ('start', 'reader'))
        self.assertEqual(modules.selected(), ['reader'])
        docker.assert_not_called()
        read.assert_not_called()

    @unittest.skipUnless(shutil.which('docker'), 'Docker Compose unavailable for read-only dummy model test')
    def test_real_compose_renders_root_relative_fragment_paths(self):
        self.add_module('reader')
        def runner(*args, files=None, **kwargs):
            command = ['docker', 'compose', '--project-directory', str(self.root), '--env-file', str(self.root / '.env'), '--project-name', 'test-pi']
            for file in files:
                command.extend(['-f', str(file)])
            result = subprocess.run([*command, *args], capture_output=True, text=True, timeout=30)
            if result.returncode:
                raise config.ConfigError('Dummy Compose model failed')
            return result
        with patch.object(modules, 'run_compose', side_effect=runner):
            model = modules.validate(['reader'])
        self.assertEqual(model['services']['reader']['volumes'][0]['source'], str(self.root / 'reader/data'))


if __name__ == '__main__':
    unittest.main()
