"""Private media playback with dummy Compose models and simulated lifecycle calls."""
import base64
from contextlib import ExitStack
import copy
import json
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

from module_fixture import ComposeFixture, REPO, access, config, doctor, modules, service_config
import backup
import releases
import update
from lib import selection


class MediaTests(ComposeFixture):
    module = 'media'
    services = ['media-gateway', 'media-vpn', 'torrserver']

    @classmethod
    def module_settings(cls):
        for other in ('browser', 'health'):
            shutil.copytree(REPO / 'modules' / other, cls.root / 'modules' / other)
        (cls.root / 'config').mkdir()
        shutil.copyfile(REPO / 'config/state-policy.json', cls.root / 'config/state-policy.json')

        def credential(name, contents):
            path = cls.root / 'local' / name
            config.atomic_write(path, contents)
            return str(path)

        return {
            'MEDIA_WIREGUARD_KEY_FILE': credential('media-key', base64.b64encode(b'm' * 32)),
            'MEDIA_WIREGUARD_ADDRESSES': '10.64.0.10/32',
            'MEDIA_OWNER_AUTH_FILE': credential('owner', 'owner:$6$fixture$' + 'a' * 86),
            'MEDIA_PLAYER_AUTH_FILE': credential('player', 'player:$6$fixture$' + 'b' * 86),
            'GLUETUN_WIREGUARD_KEY_FILE': credential('browser-key', base64.b64encode(b'b' * 32)),
            'WIREGUARD_ADDRESSES': '10.64.0.11/32',
            'WEBTOP_PASSWORD': 'browser-fixture-only',
        }

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for library in (modules, config, selection, access, service_config, backup, update):
            stack.enter_context(patch.object(library, 'ROOT', self.root))
        stack.enter_context(patch.object(config, '_run_docker', side_effect=AssertionError('Unexpected Docker call')))
        modules._write_selection(['browser'])

    def test_queue_requires_positive_same_origin_for_api_and_limits_writes(self):
        nginx = (REPO / 'modules/media/nginx.conf').read_text()
        rule = nginx.split('map "$request_method:$http_sec_fetch_site:$uri" $owner_request {')[1].split('}')[0]
        self.assertIn('default 0;', rule)
        self.assertIn('if ($owner_request = 0) { return 403; }', nginx)
        self.assertIn('location ^~ /shutdown { return 404; }', nginx)
        allow = re.findall(r'^\s*~(\S+) 1;', rule, re.M)
        def permitted(method, site, uri):
            return any(re.search(pattern, f'{method}:{site}:{uri}') for pattern in allow)
        self.assertTrue(permitted('GET', '', '/'))
        self.assertTrue(permitted('GET', 'none', '/'))
        for site in ('', 'none', 'cross-site', 'same-site', 'same-origin'):
            for path in ('/torrents', '/torrent/upload', '/settings', '/cache', '/viewed', '/storage/settings'):
                self.assertEqual(permitted('POST', site, path), site == 'same-origin')
            self.assertEqual(permitted('GET', site, '/settings'), site == 'same-origin')
            for path in ('/', '/unlisted', '/torrents/extra', '/shutdown'):
                self.assertFalse(permitted('POST', site, path))

    def test_browser_waits_for_local_health_on_every_launch(self):
        services = self.render([self.root / 'modules/browser/compose.yaml'])['services']
        self.assertEqual(services['gluetun']['environment']['FIREWALL'], 'on')
        spec = services['webtop']
        self.assertEqual(spec['entrypoint'], ['/bin/sh', '-ec'])
        command, = spec['command']
        self.assertIn('http://127.0.0.1:9999/', command)
        self.assertTrue(command.rstrip().endswith('exec /init'))
        # Exercise the rendered start loop without networking, waiting or starting a desktop.
        fake = """exec 3<<'RESPONSES'
000
503
302
200
RESPONSES
curl() { read -r code <&3 && echo "$code"; }
sleep() { echo retry; }
"""
        script = fake + command.replace('exec /init', 'echo ready')
        run = subprocess.run([*spec['entrypoint'], script], check=True, capture_output=True, text=True, timeout=10)
        self.assertEqual(run.stdout.splitlines(), ['retry'] * 3 + ['ready'])

    def test_health_service_limits_writes_and_capabilities(self):
        spec = self.render([self.root / 'modules/health/compose.yaml'])['services']['uptime-kuma']
        self.assertEqual(spec['cap_drop'], ['ALL'])
        self.assertEqual(spec['cap_add'], ['NET_RAW'])
        self.assertIn('no-new-privileges:true', spec['security_opt'])
        self.assertTrue(spec['read_only'])
        self.assertEqual([v['target'] for v in spec['volumes']], ['/app/data'])

    def test_opt_in_and_metadata_only_dry_run(self):
        (self.root / 'local/selection.json').unlink()
        self.assertEqual(modules.resolve(['media']), ['media'])
        with patch.object(modules, 'command_lock') as lock, patch.object(modules, 'run_compose') as compose, \
                patch.object(modules, 'load_env', side_effect=AssertionError('Unexpected private configuration read')):
            self.assertEqual(selection.initialize(preset='standard'), ['health'])
            before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
            self.assertEqual(modules.change(enable='media', dry_run=True)['modules'], ['health', 'media'])
            lock.assert_not_called()
            compose.assert_not_called()
            self.assertEqual({p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}, before)

    def test_only_vpn_publishes_gateway_and_owns_tunnel(self):
        services = self.model['services']
        releases.stage(self.root, services)
        self.assertEqual(sorted(services), self.services)
        vpn = services['media-vpn']
        self.assertEqual({(p['host_ip'], str(p['published']), p['target'], p.get('protocol', 'tcp')) for p in vpn['ports']},
                         {('127.0.0.1', '8090', 8080, 'tcp'), ('127.0.0.1', '8091', 8082, 'tcp')})
        self.assertEqual(vpn['cap_add'], ['NET_ADMIN'])
        self.assertEqual(vpn['sysctls']['net.ipv6.conf.all.disable_ipv6'], '1')
        env = vpn['environment']
        self.assertEqual(env['VPN_SERVICE_PROVIDER'], 'mullvad')
        self.assertEqual(env['VPN_TYPE'], 'wireguard')
        self.assertEqual(env['WIREGUARD_ADDRESSES'], self.env['MEDIA_WIREGUARD_ADDRESSES'])
        self.assertEqual(env['FIREWALL'], 'on')
        self.assertEqual(env['FIREWALL_INPUT_PORTS'], '8080,8082')
        self.assertNotIn('FIREWALL_OUTBOUND_SUBNETS', env)
        self.assertNotIn('WIREGUARD_PRIVATE_KEY', env)
        self.assertEqual(env['WIREGUARD_PRIVATE_KEY_SECRETFILE'], '/run/secrets/media_wireguard_private_key')
        self.assertEqual(env['DNS_ADDRESS'], '127.0.0.1')
        self.assertEqual(env['DNS_KEEP_NAMESERVER'], 'off')
        for name, spec in services.items():
            self.assertFalse(spec.get('privileged'))
            self.assertFalse(any('docker.sock' in v['source'] for v in spec.get('volumes', [])))
            if name == 'media-vpn':
                continue
            self.assertEqual(spec['network_mode'], 'service:media-vpn')
            self.assertEqual(spec['depends_on']['media-vpn']['condition'], 'service_healthy')
            self.assertEqual(spec['user'], self.env['PUID'] + ':' + self.env['PGID'])
            self.assertEqual(spec['cap_drop'], ['ALL'])
            self.assertTrue(spec['read_only'])
            self.assertFalse(any(spec.get(key) for key in ('ports', 'devices', 'networks', 'cap_add')))
            resolver, = [v for v in spec['volumes'] if v['target'] == '/etc/resolv.conf']
            self.assertTrue(resolver['read_only'])
            lines = Path(resolver['source']).read_text().splitlines()
            self.assertEqual([row.split() for row in lines if row.lstrip().startswith('nameserver')],
                             [['nameserver', '127.0.0.1']])
        torrserver = services['torrserver']
        self.assertFalse(torrserver.get('secrets'))
        self.assertEqual(torrserver['logging']['driver'], 'none')
        start = ' '.join(torrserver['command'])
        self.assertIn('--ip 127.0.0.1', start)
        self.assertIn('--webdav', start)
        self.assertLess(start.index('127.0.0.1:9999'), start.index('exec /usr/bin/torrserver'))

    def test_route_waits_for_enrollment_and_is_excluded_from_shared_homer(self):
        env = {'TAILNET_HOSTNAME': 'fixture.example.ts.net'}
        route, playback = access.desired_routes(self.model, env)
        self.assertEqual((route['service'], route['source_service'], route['port']), ('media-gateway', 'media-vpn', 8453))
        self.assertEqual(route['target'], 'http://127.0.0.1:8090')
        self.assertEqual((playback['service'], playback['source_service'], playback['port']), ('torrserver', 'media-vpn', 8454))
        self.assertEqual(playback['target'], 'http://127.0.0.1:8091')
        self.assertEqual(playback['url'], 'https://fixture.example.ts.net:8454/dav/')
        with patch.object(access, '_serve_snapshot', return_value=('fixture', env['TAILNET_HOSTNAME'], {})), \
                patch.object(access, '_set_listener') as publish:
            result = access.apply_routes([route, playback])
            self.assertEqual(result['pending_enrollment'], ['media-gateway', 'torrserver'])
            with patch.object(access, 'enrolled_services', return_value={'media-gateway'}):
                self.assertEqual(access.apply_routes([playback])['pending_enrollment'], ['torrserver'])
            publish.assert_not_called()
        cards = access.homer_cards(self.model, env)
        self.assertEqual([row['url'] for row in cards['owner_bookmarks']], [route['url']])
        self.assertNotIn(route['url'], cards['household_items_yaml'])
        self.assertNotIn(playback['url'], cards['household_items_yaml'])
        self.assertEqual(doctor.http_endpoint('media-gateway', self.model)[:2], (8090, 'http'))
        self.assertEqual(doctor.http_endpoint('torrserver', self.model), (8091, 'http', '/dav/'))

    def test_kodi_fields_only_after_verified_registration(self):
        env = {'TAILNET_HOSTNAME': 'fixture.example.ts.net'}
        with patch.object(access, 'audit_routes') as audit, patch.object(access, 'verify_media_listener') as probe:
            for state in ('SKIP', 'FAIL', 'PASS'):
                audit.return_value = [('torrserver', state, '', '')]
                text = access.bookmarks(self.model, env)
                for field in ('WebDAV server (HTTPS)', 'fixture.example.ts.net', '8454', 'dav/', 'player'):
                    self.assertEqual(field in text, state == 'PASS')
                self.assertNotIn('8091', text)
            probe.assert_called_once_with('torrserver', '8091')
            probe.side_effect = config.ConfigError('stale playback')
            text = access.bookmarks(self.model, env)
            self.assertIn('Kodi playback  (check private access)', text)
            self.assertNotIn('player', text)

    def test_shared_listener_selection_is_order_independent_and_unambiguous(self):
        env = {'TAILNET_HOSTNAME': 'fixture.example.ts.net'}
        original = access.desired_routes(self.model, env)
        model = copy.deepcopy(self.model)
        services = model['services']
        ports = services['media-vpn']['ports']
        ports.reverse()
        self.assertEqual(access.desired_routes(model, env), original)
        selector = services['torrserver']['labels']
        for bad in (None, '8080', '9999'):
            with patch.dict(selector, {modules.SERVE_TARGET: bad}), self.assertRaises(config.ConfigError):
                access.desired_routes(model, env)
        with patch.dict(ports[0], host_ip='0.0.0.0'), self.assertRaises(config.ConfigError):
            access.desired_routes(model, env)
        with patch.dict(ports[0], target=ports[1]['target']), self.assertRaises(config.ConfigError):
            access.desired_routes(model, env)
        ports[:] = [p for p in ports if p['target'] == 8080]
        with self.assertRaises(config.ConfigError):
            access.desired_routes(model, env)
        # A partial upgrade with a single unnamed queue listener must never
        # silently resolve the playback route to that same port.
        for consumer in ('torrserver', 'media-gateway'):
            services[consumer].pop('labels')
        with self.assertRaisesRegex(config.ConfigError, 'distinct backends'):
            access.desired_routes(model, env)

    def test_publish_verifies_running_bindings_and_dav_boundary(self):
        _, route = access.desired_routes(self.model, {'TAILNET_HOSTNAME': 'fixture.example.ts.net'})
        owner = 'a' * 64
        bindings = {'8080/tcp': [{'HostPort': '8090', 'HostIp': '127.0.0.1'}],
                    '8082/tcp': [{'HostPort': '8091', 'HostIp': '127.0.0.1'}]}
        def inspect(*args):
            row = {'id': owner, 'ports': bindings} if args[-1] == owner else {'network': 'container:' + owner}
            return SimpleNamespace(stdout=json.dumps(dict(row, running=True)))
        def ps(*args):
            return SimpleNamespace(stdout=owner if args[-1] == 'media-vpn' else 'b' * 64)
        with patch.object(access, 'run_compose', side_effect=ps), patch.object(access, 'docker', side_effect=inspect), \
                patch.object(access.http.client, 'HTTPConnection') as connect:
            # A playback-only apply must check the other binding in media-vpn, too.
            for sibling in (None, [{'HostPort': '8090', 'HostIp': '0.0.0.0'}]):
                with patch.dict(bindings, {'8080/tcp': sibling}), self.assertRaisesRegex(config.ConfigError, 'source bindings'):
                    access.verify_sources([route], model=self.model)
            with patch.dict(bindings, {'8082/tcp': bindings['8080/tcp'], '8080/tcp': bindings['8082/tcp']}), \
                    self.assertRaisesRegex(config.ConfigError, 'source bindings'):
                access.verify_sources([route], model=self.model)
            connect.assert_not_called()
            for statuses in ((401,), (200,), (404, 207), (404, 401)):
                connect.return_value.getresponse.side_effect = [SimpleNamespace(status=s) for s in statuses]
                if statuses == (404, 401):
                    access.verify_sources([route], model=self.model)
                    connect.assert_called_with('127.0.0.1', 8091, timeout=3)
                else:
                    with self.assertRaisesRegex(config.ConfigError, 'Playback'):
                        access.verify_sources([route], model=self.model)

    def test_media_update_and_secret_backup_exclude_browser(self):
        modules._write_selection(['browser', 'media'])
        model = self.render(modules.compose_files())
        self.assertTrue(set(model['services']['media-vpn']['networks']).isdisjoint(model['services']['gluetun']['networks']))
        for service in self.services:
            self.assertEqual(update.update_scope(model, [service]), self.services)
        self.assertEqual(update.update_scope(model, module='media'), self.services)
        self.assertEqual(update.update_scope(model, ['webtop']), ['gluetun', 'webtop'])
        policies = backup.state_policy()
        self.assertEqual(policies['torrserver'], [{'target': '/config', 'kind': 'essential', 'consistency': 'stop'}])
        stage = self.root / 'recovery'
        files = backup.copy_private_config(stage, model, self.services)
        copies = {row['compose_secret']: row for row in files if 'compose_secret' in row}
        self.assertEqual(set(copies), {'media_wireguard_private_key', 'media_owner_auth', 'media_player_auth'})
        for row in copies.values():
            target = stage / row['path']
            self.assertTrue(target.is_relative_to(stage / 'config/compose-secrets'))
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(target.read_bytes(), Path(row['source_path']).read_bytes())

    def test_gateway_enrollment_requires_original_writer_and_nonempty_state(self):
        state = self.root / 'retained-queue'
        state.mkdir(mode=0o700)
        writer = {'type': 'bind', 'kind': 'essential', 'source': str(state)}
        records = [{'service': name, 'image_reference': self.model['services'][name]['image'],
                    'was_running': False, 'mounts': [writer] if name == 'torrserver' else []}
                   for name in self.services]
        args = (self.model, modules.compose_files(['media']), self.services,
                modules.metadata_for_services(['media']), self.env)
        with patch.object(access, 'enrolled_services', return_value={'media-gateway'}), \
                patch.object(modules, 'run_compose') as compose, patch.object(access, 'check_unpublished') as routes, \
                patch.object(backup, 'inventory', return_value=records) as inventory:
            compose.return_value.stdout = 'media-gateway\nmedia-vpn\n'
            with self.assertRaisesRegex(config.ConfigError, 'no retained container'):
                modules._check_reenable(*args)
            inventory.assert_not_called()
            compose.return_value.stdout += 'torrserver\n'
            with self.assertRaisesRegex(config.ConfigError, 'empty state'):
                modules._check_reenable(*args)
            routes.assert_not_called()
            config.atomic_write(state / 'queue', 'fixture')
            releases.stage(self.root, self.model['services'])
            for row in records:
                service = row['service']
                mounts = [{'Type': 'bind', 'Source': item['source'], 'Destination': item['target'], 'RW': False}
                          for item in self.model['services'][service].get('volumes', []) if item.get('read_only')]
                row['releases'] = releases.verify_mounts(self.root, service, mounts)
            self.assertEqual(modules._check_reenable(*args), self.services)
            routes.assert_called_once()

    def test_scoped_rollback_and_disable_preserve_browser_core_and_media_state(self):
        def run(*args, **kwargs):
            return SimpleNamespace(stdout='same-core-ids' if '--quiet' in args else '')

        with patch.object(modules, '_model', side_effect=lambda files, **kw: self.render(files)), \
                patch.object(modules.socket, 'socket'), patch.object(service_config, 'check_docker_versions'), \
                patch.object(access, 'ts_container', return_value='a' * 64), patch.object(access, '_serve_status', return_value={}), \
                patch.object(update, 'record_clean_deployment'), patch.object(modules, '_readiness') as ready, \
                patch.object(modules, 'run_compose', side_effect=run) as compose:
            ready.side_effect = [config.ConfigError('Media failed readiness'), None]
            with self.assertRaisesRegex(config.ConfigError, 'previous selection restored'):
                modules.change(enable='media')
            self.assertEqual(modules.selected(), ['browser'])
            ready.assert_called_once_with(self.services)
            ready.reset_mock()

            result = modules.change(enable='media')
            self.assertEqual(result['status'], 'NEEDS_CONFIGURATION')
            self.assertEqual(modules.selected(), ['browser', 'media'])
            ready.assert_called_once_with(self.services)
            marker = self.root / 'torrserver/config/retained'
            self.assertTrue(marker.parent.is_dir())
            config.atomic_write(marker, 'fixture')
            modules.change(disable='media')
            self.assertEqual(modules.selected(), ['browser'])
        self.assertEqual(marker.read_text(), 'fixture')
        mutations = [call.args for call in compose.call_args_list if call.args[0] != 'ps']
        self.assertEqual(mutations, [('up', '-d', '--no-deps', '--pull', 'never', *self.services),
                                     ('stop', *self.services)] * 2)
