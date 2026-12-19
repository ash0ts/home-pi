"""Optional anime with dummy media credentials and no running services."""
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
from types import SimpleNamespace
from unittest.mock import call, patch

from module_fixture import ComposeFixture, REPO, access, config, doctor, modules, service_config
import backup
import test_media
import update
from lib import selection


class AnimeModuleTests(ComposeFixture):
    # Render media alone first so every new listener, secret or route is visible.
    module = 'media'

    @classmethod
    def module_settings(cls):
        shutil.copytree(REPO / 'modules/anime', cls.root / 'modules/anime')
        return {**test_media.MediaTests.module_settings.__func__(cls),
                'TAILNET_HOSTNAME': 'fixture.example.ts.net'}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.combined = cls.render([cls.root / 'modules' / name / 'compose.yaml' for name in ('media', 'anime')])
        cls.anime = cls.combined['services']['anime']

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for library in (modules, config, selection, access, service_config, backup, update):
            stack.enter_context(patch.object(library, 'ROOT', self.root))
        render = config._run_docker

        def config_only(args, **kwargs):
            # Keep the real fragment check with --no-consistency. The anime
            # service references media services defined in a separate file.
            if args != ('compose', 'version', '--short') and (
                    args[0] != 'compose' or 'config' not in args or str(self.envfile) not in args):
                raise AssertionError('Expected a read-only dummy Compose model render')
            env = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME'], 'DOCKER_HOST': 'unix:///tmp/no-daemon.sock'}
            if 'DOCKER_CONFIG' in os.environ:
                env['DOCKER_CONFIG'] = os.environ['DOCKER_CONFIG']
            with patch.dict(os.environ, env, clear=True):
                return render(args, **kwargs)

        stack.enter_context(patch.object(config, '_run_docker', config_only))
        modules._write_selection(['media'])

    def test_opt_in_adds_media_dependency_but_never_the_reverse(self):
        (self.root / 'local/selection.json').unlink()
        self.assertEqual(selection.initialize(preset='standard', dry_run=True), ['health'])
        modules._write_selection(['media'])
        self.assertEqual(modules.resolve(['media']), ['media'])
        self.assertEqual(modules.resolve(['anime']), ['media', 'anime'])
        with patch.object(modules, 'command_lock') as lock, patch.object(modules, 'load_env') as env, \
                patch.object(modules, 'run_compose') as compose:
            self.assertEqual(modules.change(enable='anime', dry_run=True)['modules'], ['media', 'anime'])
            lock.assert_not_called()
            env.assert_not_called()
            compose.assert_not_called()
        self.assertEqual(modules.selected(), ['media'])
        self.assertFalse((self.root / 'anime').exists())
        modules._write_selection(['media', 'anime'])
        with self.assertRaisesRegex(config.ConfigError, 'dependency'):
            modules.change(disable='media', dry_run=True)

    def test_only_the_bridge_shares_the_vpn_and_the_owner_gets_a_separate_origin(self):
        app = self.anime
        bridge = self.combined['services']['anime-bridge']
        gateway = self.combined['services']['anime-gateway']
        self.assertEqual(self.model['secrets'], self.combined['secrets'])
        self.assertEqual(self.model['services']['media-vpn']['ports'], self.combined['services']['media-vpn']['ports'])
        routes = {r['service']: r for r in access.desired_routes(self.combined, self.env)}
        self.assertEqual(routes.pop('anime-gateway')['port'], 8455)
        self.assertEqual(list(routes.values()), access.desired_routes(self.model, self.env))
        self.assertIn('anime-gateway', access.enrollable_services())
        self.assertEqual(app['network_mode'], 'none')
        self.assertEqual(bridge['network_mode'], 'service:media-vpn')
        self.assertEqual(bridge['depends_on']['media-vpn']['condition'], 'service_healthy')
        self.assertEqual(list(gateway['networks']), ['anime-private'])
        network = self.combined['networks']['anime-private']
        self.assertFalse(network.get('internal'))
        for key in ('enable_ip_masquerade', 'enable_icc'):
            self.assertEqual(network['driver_opts']['com.docker.network.bridge.' + key], 'false')
        self.assertEqual(gateway['ports'][0]['host_ip'], '127.0.0.1')
        self.assertEqual([s['source'] for s in gateway['secrets']], ['media_owner_auth'])
        for spec in (app, bridge, gateway):
            self.assertEqual(spec['user'], self.env['PUID'] + ':' + self.env['PGID'])
            self.assertEqual(spec['cap_drop'], ['ALL'])
            self.assertTrue(spec['read_only'])
            self.assertEqual(spec['logging']['driver'], 'none')
            if spec != gateway:
                for key in ('ports', 'networks', 'secrets', 'devices', 'privileged', 'cap_add'):
                    self.assertFalse(spec.get(key), key)
        for spec, targets, writable in [
            (app, {'/data', '/app', '/web', '/rpc'}, {'/data', '/web'}),
            (bridge, {'/app', '/rpc', '/etc/resolv.conf'}, {'/rpc'}),
            (gateway, {'/app', '/web'}, set()),
        ]:
            mounts = {row['target']: row for row in spec['volumes']}
            self.assertEqual(set(mounts), targets)
            self.assertEqual({t for t, v in mounts.items() if not v.get('read_only')}, writable)
            self.assertTrue(Path(mounts['/app']['source']).is_relative_to(self.root / 'local/releases/anime'))
        for name, service in self.combined['services'].items():
            if name != 'anime':
                self.assertFalse(any(row.get('source') == str(self.root / 'anime/data') for row in service.get('volumes', [])))
        self.assertEqual(doctor.http_endpoint('anime-gateway', self.combined), (8092, 'http', '/'))

    def test_only_verified_owner_bookmark_and_gateway_can_reach_anime(self):
        url = 'https://fixture.example.ts.net:8455/'
        with patch.object(access, 'audit_routes') as audit, patch.object(access, 'verify_media_listener') as verify:
            for state in ('SKIP', 'FAIL', 'PASS'):
                audit.return_value = [('media-gateway', 'PASS', '', ''), ('torrserver', 'PASS', '', ''),
                                      ('anime-gateway', state, '', '')]
                text = access.bookmarks(self.combined, self.env)
                self.assertIn('Library', text)
                self.assertEqual(url in text, state == 'PASS')
                self.assertNotIn('/anime/', text)
                self.assertNotIn(url, access.bookmarks(self.model, self.env))
            self.assertEqual(verify.call_args_list.count(call('anime-gateway', '8092')), 1)
            self.assertIn(call('media-gateway', '8090'), verify.call_args_list)
            self.assertIn(call('torrserver', '8091'), verify.call_args_list)
            verify.side_effect = config.ConfigError('stale app')
            self.assertNotIn(url, access.bookmarks(self.combined, self.env))
        self.assertNotIn(':8455', access.homer_cards(self.combined, self.env)['household_items_yaml'])
        media = (self.root / 'modules/media/nginx.conf').read_text()
        self.assertIn('location ^~ /anime/ { return 404; }', media)
        self.assertEqual(media.count('if ($server_port != 8082) { return 404; }'), 2)
        gateway = (self.root / 'modules/anime/app/nginx.conf').read_text()
        for source in (media, gateway):
            self.assertIn('proxy_pass_request_headers off;', source)
            self.assertNotIn('$http_tailscale', source)
        self.assertIn('auth_basic_user_file /run/secrets/media_owner_auth;', gateway)
        self.assertIn('limit_except GET POST { deny all; }', gateway)
        self.assertIn('unix:/web/owner.sock', gateway)
        self.assertNotIn('media_player_auth', gateway)

    def test_backup_and_updates_follow_media_namespace_only_when_enabled(self):
        self.assertNotIn('anime', backup.state_policy())
        modules._write_selection(['media', 'anime', 'browser'])
        model = self.render(modules.compose_files())
        self.assertEqual(backup.state_policy()['anime'][0], {'target': '/data', 'kind': 'essential', 'consistency': 'stop'})
        self.assertTrue(backup.state_policy()['anime'][1]['exclude'])
        self.assertTrue(backup.state_policy()['anime-bridge'][0]['exclude'])
        coupled = ['anime', 'anime-bridge', 'anime-gateway', 'media-gateway', 'media-vpn', 'torrserver']
        for name in ('media', 'anime'):
            self.assertEqual(update.update_scope(model, module=name), coupled)
        self.assertEqual(update.update_scope(model, ['media-vpn']), coupled)
        self.assertEqual(update.update_scope(model, ['webtop']), ['gluetun', 'webtop'])

    def test_existing_private_state_cannot_be_replaced_or_silently_repaired(self):
        data = self.root / 'anime/data'
        data.mkdir(parents=True, mode=0o700)
        self.addCleanup(shutil.rmtree, data.parent)
        config.atomic_write(data / 'owner.json', '{}')
        args = (self.combined, modules.compose_files(['anime']), ['anime'],
                modules.metadata_for_services(['anime']), self.env)
        with patch.object(modules, 'run_compose', return_value=SimpleNamespace(stdout='')), \
                self.assertRaisesRegex(config.ConfigError, 'Essential state'):
            modules._check_reenable(*args)
        data.chmod(0o755)
        with self.assertRaisesRegex(config.ConfigError, '0700'):
            service_config.prepare_bind_directories(self.combined, self.env)
        self.assertEqual(data.stat().st_mode & 0o777, 0o755)
        self.assertEqual((data / 'owner.json').read_text(), '{}')

    def test_scoped_rollback_enable_disable_preserves_media_and_private_state(self):
        def run(*args, **kwargs):
            if args[0] == 'config':
                return config.run_compose(*args, **kwargs)
            return SimpleNamespace(stdout='same-core-ids' if '--quiet' in args else '')

        data = self.root / 'anime/data'
        self.addCleanup(shutil.rmtree, data.parent, ignore_errors=True)
        names = ['anime', 'anime-bridge', 'anime-gateway']
        with patch.object(modules, '_check_media_dependency'), \
                patch.object(service_config, 'check_docker_versions'), patch.object(update, 'record_clean_deployment'), \
                patch.object(access, '_serve_snapshot') as inspect, patch.object(access, '_set_listener') as publish, \
                patch.object(modules, '_readiness') as ready, patch.object(modules, 'run_compose', side_effect=run) as compose:
            inspect.return_value = ('fixture', 'fixture.example.ts.net', {})
            ready.side_effect = [config.ConfigError('fixture readiness failure'), None]
            with self.assertRaisesRegex(config.ConfigError, 'previous selection restored'):
                modules.change(enable='anime')
            self.assertEqual(modules.selected(), ['media'])
            result = modules.change(enable='anime')
            self.assertEqual(result['services_changed'], names)
            self.assertEqual(result['status'], 'NEEDS_CONFIGURATION')
            self.assertEqual(modules.selected(), ['media', 'anime'])
            ready.assert_called_with(names)
            self.assertEqual(data.stat().st_mode & 0o777, 0o700)
            mounts = [{'Destination': '/data', 'Source': str(data)}]
            self.assertEqual(doctor.ownership_observation('anime', self.anime, mounts)['status'], 'PASS')
            config.atomic_write(data / 'owner.json', '{}')
            self.assertEqual(modules.change(disable='anime')['services_changed'], names)
            self.assertEqual(modules.selected(), ['media'])
            inspect.assert_called()
            publish.assert_not_called()
        self.assertEqual((data / 'owner.json').read_text(), '{}')
        changes = [c.args for c in compose.call_args_list if c.args[0] not in ('ps', 'config')]
        self.assertEqual(changes, [('up', '-d', '--no-deps', '--pull', 'never', *names), ('stop', *names)] * 2)
