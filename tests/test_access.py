import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import access
import modules
from lib import selection
from lib.config import ConfigError


def model():
    return {'services': {'homer': {'ports': [{'host_ip': '127.0.0.1', 'published': '8080', 'target': 8080}]},
                         'pihole': {'environment': {'FTLCONF_webserver_port': '127.0.0.1:8081', 'FTLCONF_dns_listeningMode': 'local'}}}}


class AccessTests(unittest.TestCase):
    def test_personal_policy_separates_admin_queue_and_projector_by_device(self):
        import ipaddress

        private = Path(__file__).resolve().parents[1] / 'config/tailscale-personal-policy.example.json'
        policy = json.loads(private.read_text())
        self.assertEqual(policy['tagOwners'], {'tag:home-pi': ['owner@example.com']})
        allowed = {
            'owner-mac': {'homer', 'pihole', 'uptime-kuma', 'media-gateway', 'anime-gateway'},
            'owner-phone': {'homer', 'media-gateway', 'anime-gateway'},
            'projector': {'torrserver'},
            'other-device': set(),
        }
        self.assertEqual(set(policy['hosts']), set(allowed))
        addresses = {ipaddress.ip_address(value) for value in policy['hosts'].values()}
        self.assertEqual(len(addresses), len(allowed))
        self.assertTrue(all(ip in ipaddress.ip_network('100.64.0.0/10') for ip in addresses))

        apps = set(access.CORE_ROUTES) | {entry['service'] for meta in modules.catalog().values()
                                           for entry in meta['access']}
        routes = access.route_definitions({'services': dict.fromkeys(apps)})
        ports = {app: routes[app][0] for app in apps}
        grants = {(src, dst, ip) for rule in policy['grants'] for src in rule['src']
                  for dst in rule['dst'] for ip in rule['ip']}
        self.assertEqual(grants, {(src, 'tag:home-pi', f'tcp:{ports[app]}')
                                  for src, names in allowed.items() for app in names})
        tests = {(row['src'], row['proto']): row for row in policy['tests']}
        protected = {22, 53, 3001, 8080, 8081, 8082, 8090, 8091, 8092, 8123}
        for src, names in allowed.items():
            tcp = tests[src, 'tcp']
            denied = protected | {ports[app] for app in apps - names}
            self.assertEqual(set(tcp.get('accept', [])), {f'tag:home-pi:{ports[app]}' for app in names})
            self.assertTrue({f'tag:home-pi:{port}' for port in denied} <= set(tcp['deny']))
            self.assertIn('tag:home-pi:53', tests[src, 'udp']['deny'])

    def test_bookmarks_hide_unpublished_conflicting_and_unverified_destinations(self):
        current = model()
        env = {'TAILNET_HOSTNAME': 'fixture.example.ts.net'}
        current['services']['media-vpn'] = {'ports': [{'host_ip': '127.0.0.1', 'published': '8090'}]}
        current['services']['media-gateway'] = {'network_mode': 'service:media-vpn'}
        with patch.object(access, 'audit_routes') as audit, patch.object(access, 'verify_media_listener') as probe:
            audit.return_value = [('homer', 'PASS', '', ''), ('pihole', 'FAIL', '', ''),
                                  ('media-gateway', 'SKIP', '', '')]
            result = access.bookmarks(current, env)
            self.assertIn('Home  https://fixture.example.ts.net/', result)
            self.assertIn('Media queue  (not published)', result)
            self.assertNotIn('8443', result)
            self.assertNotIn('8453', result)
            probe.assert_not_called()
            audit.return_value = [('media-gateway', 'PASS', '', '')]
            self.assertIn('Media queue  https://fixture.example.ts.net:8453/', access.bookmarks(current, env))
            probe.assert_called_once_with('media-gateway', '8090')
            probe.side_effect = ConfigError('stale queue')
            self.assertNotIn('8453', access.bookmarks(current, env))
            audit.return_value = [('routes', 'NEEDS_CONFIGURATION', '', '')]
            with self.assertRaises(ConfigError):
                access.bookmarks(current, env)

    def test_policy_examples_match_private_routes_and_separate_dns(self):
        # Check the example files against the catalog. Live policy evaluation
        # still needs the owner's full policy and real tailnet identities.
        config = Path(__file__).resolve().parents[1] / 'config'
        base = json.loads((config / 'tailscale-policy.example.json').read_text())
        apps = json.loads((config / 'tailscale-apps-policy.example.json').read_text())
        dns = json.loads((config / 'tailscale-dns-policy.example.json').read_text())
        shared = 'group:household'
        owner = 'group:home-admins'
        for fragment, names, household in (
            (base, {'homer', 'pihole', 'uptime-kuma'}, {'homer'}),
            (apps, {'home-assistant', 'syncthing'}, {'home-assistant'}),
        ):
            routes = access.route_definitions({'services': dict.fromkeys(names)})
            grants = {(src, dst, ip) for grant in fragment['grants']
                      for src in grant['src'] for dst in grant['dst'] for ip in grant['ip']}
            self.assertEqual(grants, {(group, 'tag:home-pi', f'tcp:{routes[name][0]}')
                                      for group, services in [(owner, names), (shared, household)] for name in services})
            for user, allowed in [('owner', names), ('resident', household), ('denied-user', set())]:
                tests = [test for test in base['tests'] + apps['tests']
                         if test['src'] == f'{user}@example.com' and test['proto'] == 'tcp']
                for name in names:
                    expected = 'accept' if name in allowed else 'deny'
                    self.assertTrue(any(f'tag:home-pi:{routes[name][0]}' in t.get(expected, []) for t in tests))
        self.assertEqual(dns['grants'], [{'src': ['group:home-dns'], 'dst': ['tag:home-pi'], 'ip': ['tcp:53', 'udp:53']}])
        for user, expected in [('personal-user', 'accept'), ('denied-user', 'deny')]:
            self.assertEqual({test['proto'] for test in dns['tests'] if test['src'] == f'{user}@example.com'
                              and 'tag:home-pi:53' in test.get(expected, [])}, {'tcp', 'udp'})

    def test_loopback_and_separate_dns_admin_policy(self):
        self.assertTrue(access.validate_access(model(), {}))
        for ip in ('0.0.0.0', '::', '8.8.8.8'):
            with self.assertRaises(ConfigError):
                access.validate_access(model(), {'ADMIN_BIND_IP': ip, 'ACK_LAN_ADMIN': 'yes'})
        modified = model()
        modified['services']['homer']['ports'][0]['host_ip'] = '0.0.0.0'
        with self.assertRaises(ConfigError):
            access.validate_access(modified, {})

    def test_duplicate_ports_and_host_admin_rejected(self):
        modified = model()
        modified['services']['another'] = copy.deepcopy(modified['services']['homer'])
        with self.assertRaises(ConfigError):
            access.validate_access(modified, {})
        modified = model()
        modified['services']['pihole']['environment']['FTLCONF_webserver_port'] = '80'
        with self.assertRaises(ConfigError):
            access.validate_access(modified, {})

    def test_remote_dns_still_requires_review_and_loopback_admin(self):
        modified = model()
        modified['services']['pihole']['environment']['FTLCONF_dns_listeningMode'] = 'all'
        env = {'PIHOLE_LISTENING_MODE': 'all', 'ACK_REMOTE_DNS': 'yes'}
        self.assertTrue(access.validate_access(modified, env))
        with self.assertRaises(ConfigError):
            access.validate_access(modified, {'PIHOLE_LISTENING_MODE': 'all'})
        with self.assertRaises(ConfigError):
            access.validate_access(modified, {})
        modified['services']['pihole']['environment']['FTLCONF_webserver_port'] = '0.0.0.0:8081'
        with self.assertRaises(ConfigError):
            access.validate_access(modified, env)

    def test_https_urls_and_backend_from_model(self):
        rows = access.desired_routes(model(), {'TAILNET_HOSTNAME': 'pi.fixture.ts.net'})
        self.assertEqual(rows[0]['url'], 'https://pi.fixture.ts.net/')
        self.assertEqual(rows[1]['target'], 'http://127.0.0.1:8081')
        self.assertEqual(rows[1]['url'], 'https://pi.fixture.ts.net:8443/admin/')

    def test_optional_routes_come_only_from_catalog(self):
        selected = model()
        selected['services']['uptime-kuma'] = {'ports': [{'host_ip': '127.0.0.1', 'published': '3001'}]}
        with patch.object(modules, 'catalog', return_value={}):
            rows = access.desired_routes(selected, {'TAILNET_HOSTNAME': 'pi.fixture.ts.net'})
        self.assertEqual({r['service'] for r in rows}, {'homer', 'pihole'})
        entries = modules.catalog()
        entries['health']['access'][0]['https_port'] = 9123
        with patch.object(modules, 'catalog', return_value=entries):
            rows = access.desired_routes(selected, {'TAILNET_HOSTNAME': 'pi.fixture.ts.net'})
        self.assertEqual([(r['port'], r['enrollment_required']) for r in rows if r['service'] == 'uptime-kuma'], [(9123, True)])

    def test_unrelated_subpaths_and_funnel_preserved(self):
        config = {'TCP': {'443': {'HTTPS': True}}, 'Web': {'pi.fixture.ts.net:443': {'Handlers': {'/other': {'Proxy': 'http://127.0.0.1:1234'}}}}}
        with self.assertRaises(ConfigError):
            access.current_proxy(config, 'pi.fixture.ts.net', 443)
        with self.assertRaises(ConfigError):
            access.current_proxy({'AllowFunnel': {'pi.fixture.ts.net:443': True}}, 'pi.fixture.ts.net', 443)

    def test_first_run_enrollment_keeps_route_pending(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(access, 'ROOT', Path(directory)), patch.object(access, 'ts_container', return_value='a'*64):
            calls = []
            def fake(*args):
                calls.append(args)
                return SimpleNamespace(stdout=json.dumps({'BackendState': 'Running', 'Self': {'DNSName': 'pi.fixture.ts.net'}}) if args[3] == 'status' else '{}')
            route = {'service': 'portainer', 'port': 8447, 'target': 'https+insecure://127.0.0.1:9443', 'hostname': 'pi.fixture.ts.net', 'enrollment_required': True}
            with patch.object(access, 'docker', side_effect=fake):
                result = access.apply_routes([route])
            self.assertEqual(result['status'], 'NEEDS_CONFIGURATION')
            self.assertFalse(any('--bg' in call for call in calls))

    def test_legacy_webtop_requires_explicit_namespace_migration(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(selection, 'ROOT', Path(directory)), patch.object(selection, 'load_env', return_value={'COMPOSE_PROJECT_NAME': 'old'}), patch.object(selection, 'docker', return_value=SimpleNamespace(stdout='pihole\nwebtop\n')):
            with self.assertRaisesRegex(ConfigError, 'partial service set'):
                selection.initialize(existing=True)
            self.assertFalse((Path(directory) / 'local/selection.json').exists())

    def test_selection_preserves_existing_apps_and_never_starts(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(selection, 'ROOT', Path(directory)), patch.object(selection, 'load_env', return_value={'COMPOSE_PROJECT_NAME': 'old'}), patch.object(selection, 'docker', return_value=SimpleNamespace(stdout='pihole\nhomer\ntailscale\nwebtop\ngluetun\nportainer\ndozzle\nwatchtower\n')) as call:
            self.assertEqual(selection.initialize(existing=True), ['administration', 'browser'])
            self.assertEqual(call.call_args.args[0], 'ps')
            with patch.object(selection, 'selected', return_value=['administration', 'browser']):
                self.assertEqual(selection.initialize(preset='standard'), ['administration', 'browser'])

    def test_unknown_migration_service_is_not_silently_dropped(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(selection, 'ROOT', Path(directory)), patch.object(selection, 'load_env', return_value={'COMPOSE_PROJECT_NAME': 'old'}), patch.object(selection, 'docker', return_value=SimpleNamespace(stdout='pihole\nunrecognized\n')):
            with self.assertRaises(ConfigError):
                selection.initialize(existing=True)
            self.assertFalse((Path(directory)/'local/selection.json').exists())

    def test_access_rejects_ignored_arguments_before_private_reads_or_mutations(self):
        invalid = [[command, '--dry-run'] for command in ('plan', 'homer', 'bookmarks')]
        invalid += [[command, '--yaml'] for command in ('apply', 'plan', 'remove', 'enroll', 'unenroll', 'bookmarks')]
        invalid += [[command, *scope] for command in ('homer', 'bookmarks')
                    for scope in (['homer'], ['--services', 'homer'])]
        invalid += [['apply', '--serv', 'homer'], ['apply', '--services'], ['plan', 'homer', '--dry-run']]
        with patch.object(sys, 'stderr'), patch.object(access, 'load_env', side_effect=AssertionError), \
                patch.object(access, 'run_compose', side_effect=AssertionError), \
                patch.object(access, 'command_lock', side_effect=AssertionError), \
                patch.object(access, 'reject_root', side_effect=AssertionError), \
                patch('service_config.check_docker_versions', side_effect=AssertionError):
            for args in invalid:
                with self.subTest(args=args), self.assertRaises(SystemExit) as error:
                    access.main(args)
                self.assertEqual(error.exception.code, 2)

    def test_mutating_access_previews_are_offline_and_check_the_account(self):
        with patch.object(access, 'reject_root') as guard, patch.object(access, 'command_lock', side_effect=AssertionError), \
                patch.object(access, 'load_env', side_effect=AssertionError), patch.object(access, 'docker', side_effect=AssertionError), \
                patch.object(access, 'run_compose', side_effect=AssertionError), patch.object(access, 'atomic_write', side_effect=AssertionError), \
                patch('service_config.check_docker_versions', side_effect=AssertionError), patch('builtins.print') as output:
            for command in ('enroll', 'unenroll', 'remove', 'apply'):
                with self.subTest(command=command):
                    guard.reset_mock()
                    self.assertEqual(access.main([command, 'uptime-kuma', '--dry-run']), 0)
                    guard.assert_called_once_with()
                    self.assertTrue(json.loads(output.call_args.args[0])['dry_run'])

    def test_version_gate_blocks_publication_but_allows_planning_and_removal(self):
        with patch('service_config.check_docker_versions', side_effect=ConfigError('private-value')) as versions, \
                patch.object(access, 'reject_root'), patch.object(access, 'command_lock') as lock, \
                patch.object(access, 'load_env', return_value={'TAILNET_HOSTNAME': 'pi.fixture.ts.net'}), \
                patch.object(access, 'run_compose', return_value=SimpleNamespace(stdout=json.dumps(model()))), \
                patch.object(access, 'apply_routes') as apply, patch.object(access, 'remove_routes') as remove, \
                patch('builtins.print') as output:
            with patch.object(sys, 'argv', ['access.py', 'apply']):
                self.assertEqual(access.main(), 1)
            versions.assert_called_once_with()
            lock.assert_not_called()
            apply.assert_not_called()
            self.assertNotIn('private-value', str(output.call_args))
            with patch.object(sys, 'argv', ['access.py', 'plan']):
                self.assertEqual(access.main(), 0)
            remove.return_value = {'status': 'PASS'}
            with patch.object(sys, 'argv', ['access.py', 'remove', '--services', 'homer']):
                self.assertEqual(access.main(), 0)
            remove.assert_called_once_with(['homer'])
            versions.assert_called_once_with()

    def test_apply_reads_selection_and_settings_while_holding_lock(self):
        events = []
        with patch.object(sys, 'argv', ['access.py', 'apply', '--services', 'homer']), \
                patch('service_config.check_docker_versions'), patch.object(access, 'reject_root'), \
                patch.object(access, 'command_lock') as lock, patch('builtins.print'), \
                patch.object(access, 'load_env', side_effect=lambda: events.append('env') or {'TAILNET_HOSTNAME': 'pi.fixture.ts.net'}), \
                patch.object(access, 'run_compose', side_effect=lambda *args: events.append('model') or SimpleNamespace(stdout=json.dumps(model()))), \
                patch.object(access, 'apply_routes', side_effect=lambda rows, model: events.append(rows[0]['service'])):
            lock.return_value.__enter__.side_effect = lambda: events.append('enter')
            lock.return_value.__exit__.side_effect = lambda *args: events.append('exit')
            self.assertEqual(access.main(), 0)
        self.assertEqual(events, ['enter', 'env', 'model', 'homer', 'exit'])


class RouteMutationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / 'local').mkdir()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(patch.stopall)
        patch.object(access, 'ROOT', self.root).start()
        patch.object(access, 'ts_container', return_value='a' * 64).start()
        self.config = {}
        self.calls = []
        self.ignore_delete = False
        patch.object(access, 'docker', side_effect=self.docker).start()

    def route(self, service='homer', port=443, backend=8080):
        return {'service': service, 'port': port, 'target': f'http://127.0.0.1:{backend}',
                'hostname': 'pi.fixture.ts.net', 'enrollment_required': False, 'source_service': service}

    def publish(self, row, target=None):
        self.config.setdefault('TCP', {})[str(row['port'])] = {'HTTPS': True}
        self.config.setdefault('Web', {})[f"pi.fixture.ts.net:{row['port']}"] = {'Handlers': {'/': {'Proxy': target or row['target']}}}

    def write_owned(self, rows):
        path = self.root / 'local/routes-owned.json'
        path.write_text(json.dumps({'schema_version': 1, 'routes': rows}))
        path.chmod(0o600)
        return path

    def docker(self, *args):
        self.calls.append(args)
        if args[3:] == ('status', '--json'):
            return SimpleNamespace(stdout=json.dumps({'BackendState': 'Running', 'Self': {'DNSName': 'pi.fixture.ts.net.'}}))
        if args[3:] == ('serve', 'status', '--json'):
            return SimpleNamespace(stdout=json.dumps(self.config))
        if '--bg' in args:
            port = int(next(value.split('=')[1] for value in args if value.startswith('--https=')))
            self.publish(self.route(port=port), target=args[-1] + '/')
        elif args[-1] == 'off':
            port = next(value.split('=')[1] for value in args if value.startswith('--https='))
            if not self.ignore_delete:
                self.config.get('TCP', {}).pop(port, None)
                self.config.get('Web', {}).pop(f'pi.fixture.ts.net:{port}', None)
        return SimpleNamespace(stdout='{}')

    def mutations(self):
        return [call for call in self.calls if '--bg' in call or call[-1] == 'off']

    def test_blanket_apply_cannot_expand_a_phone_installation(self):
        env = {'TAILNET_HOSTNAME': 'pi.fixture.ts.net'}
        routes = access.desired_routes(model(), env)
        homer = next(row for row in routes if row['service'] == 'homer')
        self.write_owned([homer])
        self.publish(homer)
        with patch.object(access, 'reject_root'), patch.object(access, 'command_lock'), \
                patch('service_config.check_docker_versions'), patch.object(access, 'load_env', return_value=env), \
                patch.object(access, 'run_compose', return_value=SimpleNamespace(stdout=json.dumps(model()))), \
                patch('builtins.print') as output, patch.object(access, 'verify_sources'):
            self.assertEqual(access.main(['apply']), 1)
            self.assertIn('Name the services', str(output.call_args))
            self.assertEqual(self.mutations(), [])
            self.assertEqual(access.main(['apply', 'homer']), 0)
            self.assertEqual(set(self.config['TCP']), {'443'})

    def test_remove_and_unenroll_projector_preserves_private_queue(self):
        queue = dict(self.route('media-gateway', 8453, 8090), source_service='media-vpn',
                     container_port=8080, enrollment_required=True)
        playback = dict(self.route('torrserver', 8454, 8091), source_service='media-vpn',
                        container_port=8082, enrollment_required=True)
        with patch.object(access, 'verify_sources'):
            access.enroll_services(['media-gateway'])
            self.assertEqual(access.apply_routes([queue, playback])['pending_enrollment'], ['torrserver'])
            before = copy.deepcopy(self.config)
            enrolled = access.enroll_services(['torrserver'])
            self.assertIn('./pi access plan torrserver', enrolled['next_action'])
            self.assertIn('./pi access apply torrserver', enrolled['next_action'])
            self.assertNotIn('media-gateway', enrolled['next_action'])
            self.assertEqual(access.apply_routes([playback])['status'], 'PASS')
            self.assertEqual(set(self.config['TCP']), {'8453', '8454'})
            access.remove_routes(['torrserver'])
            access.unenroll_services(['torrserver'])
        self.assertEqual(self.config, before)
        self.assertEqual(access.enrolled_services(), {'media-gateway'})
        self.assertEqual(access.owned_routes(self.root / 'local/routes-owned.json'), [queue])

    def audit(self, env=None):
        selected = model()
        selected['services'].update({'tailscale': {}, 'uptime-kuma': {'ports': [{'host_ip': '127.0.0.1', 'published': '3001'}]}})
        before = copy.deepcopy(self.config)
        start = len(self.calls)
        with patch.object(access, 'atomic_write') as write, patch.object(access, 'command_lock') as lock:
            rows = access.audit_routes(selected, {'TAILNET_HOSTNAME': 'pi.fixture.ts.net'} if env is None else env)
        write.assert_not_called()
        lock.assert_not_called()
        self.assertEqual(before, self.config)
        for call in self.calls[start:]:
            self.assertIn(call[3:], [('status', '--json'), ('serve', 'status', '--json')])
        for private in ('fixture.ts.net', 'private-value', '127.0.0.1', '3001', '8444'):
            self.assertNotIn(private, json.dumps(rows))
        self.assertEqual(len({row[0] for row in rows}), len(rows))
        return {service: status for service, status, _, _ in rows}

    def test_audit_ignores_unrelated_ports_and_does_not_require_publication(self):
        self.publish(self.route('private-value', 9898, 9191))
        self.assertEqual(self.audit({}), {'homer': 'SKIP', 'pihole': 'SKIP', 'uptime-kuma': 'SKIP'})
        self.publish(self.route())
        self.assertEqual(self.audit({})['homer'], 'FAIL')  # Lost private records cannot hide a listener.

    def test_backend_alias_blocks_enable_audit_and_apply_without_touching_serve(self):
        kuma = dict(self.route('uptime-kuma', 8444, 3001), enrollment_required=True)
        selected = model()
        selected['services']['uptime-kuma'] = {'ports': [{'host_ip': '127.0.0.1', 'published': '3001', 'target': 3001}]}
        endpoint = 'private-value.fixture.ts.net:10443'
        def web(proxy, path='/'):
            return {'TCP': {'10443': {'HTTPS': True}}, 'Web': {endpoint: {'Handlers': {path: {'Proxy': proxy}}}}}
        def forward(address):
            return {'TCP': {'10443': {'TCPForward': address, 'TerminateTLS': 'private-value'}}}
        for cfg in (web(kuma['target']), web('https+insecure://localhost:3001/section', '/other'),
                    web('localhost:3001/other?next=https://example.invalid/'), web('http://127.0.0.1:03001'),
                    dict(web('3001'), AllowFunnel={endpoint: True}), forward('127.0.0.1:3001'),
                    {'Foreground': {'session': web('localhost:3001')}},
                    {'Services': {'svc:private-value': web('http://[::1]:3001/')}},
                    {'Foreground': {'session': {'Services': {'svc:app': forward('[::ffff:127.0.0.1]:3001')}}}}):
            with self.subTest(config=cfg), patch.object(access, 'verify_sources') as verify:
                self.config = copy.deepcopy(cfg)
                for env in ({}, {'TAILNET_HOSTNAME': kuma['hostname']}):
                    with self.assertRaisesRegex(ConfigError, 'Another Serve handler'):
                        access.check_unpublished(selected, env, ['uptime-kuma'])
                    self.assertEqual(self.audit(env)['uptime-kuma'], 'FAIL')
                with self.assertRaisesRegex(ConfigError, 'Another Serve handler'):
                    access.apply_routes([self.route(), kuma], model=selected)
                verify.assert_not_called()
                self.assertEqual(self.config, cfg)
                self.assertEqual(self.mutations(), [])

    def test_reenable_checks_alias_on_an_explicit_lan_backend_before_enrollment(self):
        selected = model()
        selected['services']['uptime-kuma'] = {'ports': [{'host_ip': '192.0.2.10', 'published': '3001'}]}
        self.publish(self.route(port=9110), 'http://192.0.2.10:3001')
        with self.assertRaisesRegex(ConfigError, 'Another Serve handler'):
            access.check_unpublished(selected, {}, ['uptime-kuma'])
        self.assertEqual(self.mutations(), [])

    def test_invalid_secondary_listener_blocks_checks_and_redacts_private_status(self):
        for cfg in ({'Services': {'svc:example': {'TCP': {'9444': {'TCPForward': 'localhost:private-value'}}}}},
                    {'Foreground': {'session': {'Web': {'other:9444': {'Handlers': {'/': {'Proxy': []}}}}}}},
                    {'Services': ['private-value']}):
            with self.subTest(config=cfg), patch.object(access, 'verify_sources') as verify:
                self.config = cfg
                self.assertEqual(self.audit()['homer'], 'FAIL')
                with self.assertRaises(ConfigError) as failure:
                    access.apply_routes([self.route()])
                self.assertNotIn('private-value', str(failure.exception))
                verify.assert_not_called()
                self.assertEqual(self.mutations(), [])

    def test_alias_blocks_owned_listener_but_preserves_removal(self):
        row = self.route()
        self.write_owned([row])
        self.publish(row)
        self.publish(self.route('other', 9898, 8080))
        self.assertEqual(self.audit()['homer'], 'FAIL')
        with self.assertRaisesRegex(ConfigError, 'Another Serve handler'):
            access.apply_routes([row])
        self.assertEqual(self.mutations(), [])
        access.remove_routes(['homer'])
        self.assertEqual(self.config['TCP'], {'9898': {'HTTPS': True}})
        self.assertEqual(self.audit()['homer'], 'FAIL')

    def test_backend_check_preserves_unrelated_services_paths_and_forwards(self):
        self.config = {
            'Web': {'other.fixture.ts.net:9191': {'Handlers': {
                '/': {'Proxy': 'http://other.example:8080/'}, '/info': {'Text': 'private-value'},
                '/docs': {'Proxy': 'localhost:9001/8080'}, '/static': {'Path': '/example'}}}},
            'TCP': {'9191': {'HTTPS': True}, '9999': {'TCPForward': 'unix:/example app.sock'}},
            'Services': {'svc:example': {'TCP': {'443': {'TCPForward': '127.0.0.1:9191'}}}},
        }
        before = copy.deepcopy(self.config)
        self.assertEqual(self.audit()['homer'], 'SKIP')
        with patch.object(access, 'verify_sources'):
            access.apply_routes([self.route()])
        self.assertEqual(self.audit()['homer'], 'PASS')
        access.remove_routes(['homer'])
        self.assertEqual(self.config, before)

    def test_alias_created_during_source_verification_blocks_publish(self):
        def concurrent(*args, **kwargs):
            self.publish(self.route('private-value', 9898, 8080))
        with patch.object(access, 'verify_sources', side_effect=concurrent), self.assertRaises(ConfigError):
            access.apply_routes([self.route()])
        self.assertEqual(self.mutations(), [])

    def test_unrecorded_disabled_listener_requires_review_and_blocks_reenable(self):
        row = self.route('home-assistant', 8451, 8123)
        selected = model()
        selected['services']['home-assistant'] = {'ports': [{'host_ip': '127.0.0.1', 'published': '8123'}]}
        for config in ({}, {'AllowFunnel': {'pi.fixture.ts.net:8451': True}},
                       {'Foreground': {'private-value': {'TCP': {'8451': {'HTTPS': True}}}}}):
            with self.subTest():
                self.config = config
                if not config:
                    self.publish(row)
                self.assertEqual(self.audit({})['home-assistant'], 'FAIL')
                with self.assertRaises(ConfigError):
                    access.check_unpublished(selected, {'TAILNET_HOSTNAME': row['hostname']}, ['home-assistant'])
        self.assertEqual(self.mutations(), [])

    def test_failed_ownership_write_rolls_back_only_verified_creation(self):
        unrelated = self.route('other', 9191, 9999)
        self.publish(unrelated)
        original = copy.deepcopy(self.config)
        changes = []
        with patch.object(access, 'verify_sources'), patch.object(access, 'atomic_write', side_effect=OSError('private-value')), \
                self.assertRaises(access.PartialRouteError) as error:
            access.apply_routes([self.route()], created=changes)
        self.assertNotIn('private-value', str(error.exception))
        self.assertEqual(changes, [self.route()])
        access.undo_module_routes('enable', changes)
        self.assertEqual(self.config, original)
        self.assertFalse((self.root / 'local/routes-owned.json').exists())

    def test_rollback_does_not_touch_concurrent_listener_or_record(self):
        for change in ('proxy', 'owner'):
            with self.subTest(change=change):
                self.config = {}
                self.calls.clear()
                self.write_owned([])
                changes = []
                with patch.object(access, 'verify_sources'):
                    access.apply_routes([self.route()], created=changes)
                if change == 'proxy':
                    self.publish(self.route(backend=9999))
                else:
                    self.write_owned([self.route('different')])
                before = copy.deepcopy(self.config)
                with self.assertRaises(ConfigError):
                    access.undo_module_routes('enable', changes)
                self.assertEqual(self.config, before)
                self.assertEqual(len(self.mutations()), 1)

    def test_disable_rollback_restores_only_observed_owned_routes(self):
        first, missing, unrelated = self.route(), self.route('pihole', 8443, 8081), self.route('other', 9191, 9999)
        self.write_owned([first, missing, unrelated])
        self.publish(first)
        self.publish(unrelated)
        changes = []
        access.remove_routes(['homer', 'pihole', 'uptime-kuma'], removed=changes)
        self.assertEqual(changes, [(first, True), (missing, False)])
        with patch('service_config.check_docker_versions'), patch.object(access, 'verify_sources'):
            access.undo_module_routes('disable', changes)
        self.assertEqual(set(self.config['TCP']), {'443', '9191'})
        self.assertEqual(len(self.mutations()), 2)
        self.assertCountEqual(access.owned_routes(self.root / 'local/routes-owned.json'), [first, missing, unrelated])

    def test_partial_removal_undo_does_not_overwrite_a_late_concurrent_change(self):
        first, second = self.route(), self.route('pihole', 8443, 8081)
        self.write_owned([first, second])
        self.publish(first)
        self.publish(second)
        def concurrent(*args):
            result = self.docker(*args)
            if args[-1] == 'off':
                self.publish(second, 'http://127.0.0.1:9999')
            return result
        changes = []
        with patch.object(access, 'docker', side_effect=concurrent), self.assertRaisesRegex(ConfigError, 'changed during removal'):
            access.remove_routes(['homer', 'pihole'], removed=changes)
        self.assertEqual(changes, [(first, True)])
        with patch('service_config.check_docker_versions'), patch.object(access, 'verify_sources'):
            access.undo_module_routes('disable', changes)
        self.assertEqual(access.current_proxy(self.config, second['hostname'], second['port']), 'http://127.0.0.1:9999')
        self.assertEqual(len(self.mutations()), 2)

    def test_unconfirmed_write_remains_unowned_and_reports_partial_change(self):
        def ambiguous(*args):
            result = self.docker(*args)
            if '--bg' in args:
                raise ConfigError('private-value')
            return result
        changes = []
        with patch.object(access, 'docker', side_effect=ambiguous), patch.object(access, 'verify_sources'), \
                self.assertRaisesRegex(access.PartialRouteError, 'not confirmed'):
            access.apply_routes([self.route()], created=changes)
        self.assertEqual(changes, [])
        self.assertEqual(len(self.mutations()), 1)
        self.assertEqual(self.audit()['homer'], 'FAIL')

    def test_missing_enrollment_on_active_route_blocks_all_writes(self):
        kuma = {**self.route('uptime-kuma', 8444, 3001), 'enrollment_required': True}
        path = self.write_owned([kuma])
        before = path.read_bytes()
        self.publish(kuma)
        self.assertEqual(self.audit()['uptime-kuma'], 'FAIL')
        with patch.object(access, 'verify_sources') as verify, self.assertRaisesRegex(ConfigError, 'enrollment'):
            access.apply_routes([self.route(), kuma])
        verify.assert_not_called()
        self.assertEqual(self.mutations(), [])
        self.assertEqual(path.read_bytes(), before)
        access.atomic_write(self.root / 'local/access-enrollment.json', json.dumps({'services': ['uptime-kuma']}))
        self.assertEqual(self.audit()['uptime-kuma'], 'PASS')

    def test_missing_owned_route_and_stale_ownership_fail_without_leaking_names(self):
        stale = self.route('private-value', 9222, 9888)
        self.write_owned([self.route(), stale])
        self.assertEqual(self.audit(), {'homer': 'FAIL', 'pihole': 'SKIP', 'uptime-kuma': 'SKIP', 'stale': 'FAIL'})
        self.publish(stale)
        self.assertEqual(self.audit()['stale'], 'FAIL')

    def test_live_ownership_or_serve_conflict_is_redacted(self):
        row = self.route()
        self.write_owned([row])
        self.publish(row, row['target'] + '/')
        self.assertEqual(self.audit()['homer'], 'PASS')
        self.assertEqual(self.audit({}), {'routes': 'FAIL'})
        self.assertEqual(self.audit({'TAILNET_HOSTNAME': 'private-value.fixture.ts.net'}), {'routes': 'FAIL'})
        self.publish(row, 'http://127.0.0.1:9211')
        self.assertEqual(self.audit()['homer'], 'FAIL')
        self.publish(row)
        self.config['AllowFunnel'] = {'pi.fixture.ts.net:443': True}
        self.assertEqual(self.audit()['homer'], 'FAIL')
        self.config = {'Foreground': {'private-value': {'TCP': {'443': {'HTTPS': True}}}}}
        self.assertEqual(self.audit()['homer'], 'FAIL')

    def test_owned_target_drift_reported_until_explicit_apply(self):
        old = self.route(backend=8999)
        self.write_owned([old])
        self.publish(old)
        self.assertEqual(self.audit()['homer'], 'FAIL')
        with patch.object(access, 'verify_sources') as verify:
            self.assertEqual(access.apply_routes([self.route()])['status'], 'PASS')
        verify.assert_called_once_with([self.route()], model=None)
        self.assertEqual(len(self.mutations()), 1)
        self.assertEqual(self.audit()['homer'], 'PASS')

    def test_owned_service_moved_to_another_port_requires_review(self):
        old = self.route(port=8999)
        self.write_owned([old])
        self.publish(old)
        self.assertEqual(self.audit()['homer'], 'FAIL')
        with patch.object(access, 'verify_sources'), self.assertRaisesRegex(ConfigError, 'different port'):
            access.apply_routes([self.route()])
        self.assertEqual(self.mutations(), [])

    def test_private_and_live_failures_have_no_raw_diagnostics(self):
        with patch.object(access, 'docker', side_effect=ConfigError('private-value')):
            self.assertEqual(self.audit(), {'routes': 'NEEDS_CONFIGURATION'})
        with patch.object(access, 'docker', return_value=SimpleNamespace(stdout='{"BackendState":"NeedsLogin"}')):
            self.assertEqual(self.audit({}), {'routes': 'NEEDS_CONFIGURATION'})
        enrollment = self.root / 'local/access-enrollment.json'
        access.atomic_write(enrollment, '{"services": "private-value"}')
        self.assertEqual(self.audit(), {'routes': 'FAIL'})
        access.atomic_write(enrollment, '{"services": []}')
        enrollment.chmod(0o644)
        self.assertEqual(self.audit(), {'routes': 'FAIL'})
        enrollment.chmod(0o600)
        (self.root / 'local/routes-owned.json').symlink_to(self.root / 'missing')
        self.assertEqual(self.audit(), {'routes': 'FAIL'})

    def test_malformed_private_records_are_redacted_and_block_publication(self):
        enrollment = self.root / 'local/access-enrollment.json'
        for data in (b'private-value\xff', '{"services":["private-value",{}]}',
                     '{"services":["private-value"],"services":[]}', '[' * 2000):
            with self.subTest():
                access.atomic_write(enrollment, data)
                self.assertEqual(self.audit(), {'routes': 'FAIL'})
                with self.assertRaises(ConfigError) as failure:
                    access.apply_routes([self.route()])
                self.assertNotIn('private-value', str(failure.exception))
        self.assertEqual(self.calls, [])

    def test_malformed_serve_fields_fail_closed_without_echoing_inputs(self):
        row = self.route()
        self.write_owned([row])
        for field in ({'AllowFunnel': {'private-value:443': 0}}, {'TCP': {'443': {'HTTPS': 1}}},
                      {'Web': {'private-value:0443': {}}}, {'Foreground': {'session': {'TCP': {'private-value': {}}}}},
                      {'Web': {'pi.fixture.ts.net:443': {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:80\n80'}}}}}):
            with self.subTest():
                self.config = {}
                self.publish(row)
                self.config.update(field)
                self.assertEqual(self.audit()['homer'], 'FAIL')
                with self.assertRaises(ConfigError):
                    access.apply_routes([row])
        self.assertEqual(self.mutations(), [])
        for text in (b'private-value\xff', '{"TCP":{},"TCP":{}}', '[' * 2000):
            with patch.object(access, 'docker', return_value=SimpleNamespace(stdout=text)):
                self.assertEqual(self.audit(), {'routes': 'NEEDS_CONFIGURATION'})
        with patch.object(access, 'docker', side_effect=UnicodeDecodeError('utf8', b'\xff', 0, 1, 'private-value')):
            self.assertEqual(self.audit(), {'routes': 'NEEDS_CONFIGURATION'})

    def test_concurrent_change_during_earlier_apply_cannot_be_overwritten(self):
        first, second = self.route(), self.route('pihole', 8443, 8081)
        def concurrent(*args):
            result = self.docker(*args)
            if '--https=443' in args:
                self.publish(second, 'http://127.0.0.1:9999')
            return result
        with patch.object(access, 'docker', side_effect=concurrent), patch.object(access, 'verify_sources'), \
                self.assertRaisesRegex(ConfigError, 'changed during preflight'):
            access.apply_routes([first, second])
        self.assertEqual(len(self.mutations()), 1)
        self.assertEqual(access.current_proxy(self.config, second['hostname'], second['port']), 'http://127.0.0.1:9999')

    def test_late_collision_is_found_before_first_mutation(self):
        first = self.route()
        second = self.route('pihole', 8443, 8081)
        self.publish(second, 'http://127.0.0.1:1111')
        with patch.object(access, 'verify_sources'), self.assertRaises(ConfigError):
            access.apply_routes([first, second])
        self.assertEqual(self.mutations(), [])
        self.assertFalse((self.root / 'local/routes-owned.json').exists())

    def test_removal_collision_is_found_before_first_mutation(self):
        first, second = self.route(), self.route('pihole', 8443, 8081)
        self.publish(first)
        self.publish(second, 'http://127.0.0.1:9999')
        path = self.write_owned([first, second])
        previous = path.read_bytes()
        with self.assertRaises(ConfigError):
            access.remove_routes(['homer', 'pihole'])
        self.assertEqual(self.mutations(), [])
        self.assertEqual(path.read_bytes(), previous)

    def test_success_preserves_unrelated_route_and_normalizes_root_slash(self):
        unrelated = self.route('other', 9444, 9191)
        self.publish(unrelated)
        original = copy.deepcopy(self.config['Web']['pi.fixture.ts.net:9444'])
        with patch.object(access, 'verify_sources'):
            access.apply_routes([self.route()])
        self.assertEqual(self.config['Web']['pi.fixture.ts.net:9444'], original)
        access.remove_routes(['homer'])
        self.assertEqual(self.config['Web']['pi.fixture.ts.net:9444'], original)
        self.assertEqual(json.loads((self.root / 'local/routes-owned.json').read_text())['routes'], [])

    def test_changed_owned_route_cannot_be_overwritten(self):
        row = self.route()
        self.write_owned([row])
        self.publish(row, 'http://127.0.0.1:9999')
        with patch.object(access, 'verify_sources'), self.assertRaises(ConfigError):
            access.apply_routes([row])
        self.assertEqual(self.mutations(), [])

    def test_failed_delete_retains_recorded_ownership(self):
        row = self.route()
        self.publish(row)
        path = self.write_owned([row])
        previous = path.read_bytes()
        self.ignore_delete = True
        with self.assertRaisesRegex(ConfigError, 'not confirmed'):
            access.remove_routes(['homer'])
        self.assertEqual(path.read_bytes(), previous)

    def test_path_file_capability_foreground_and_foreign_hostname_preserved(self):
        row = self.route()
        fixtures = [
            {'TCP': {'443': {'HTTPS': True}}, 'Web': {'pi.fixture.ts.net:443': {'Handlers': {'/': {'Path': '/private/files'}}}}},
            {'TCP': {'443': {'HTTPS': True}}, 'Web': {'pi.fixture.ts.net:443': {'Handlers': {'/': {'Proxy': row['target'], 'AcceptAppCaps': ['private']}}}}},
            {'Foreground': {'session': {'TCP': {'443': {'HTTPS': True}}}}},
            {'Web': {'other.fixture.ts.net:443': {'Handlers': {'/': {'Proxy': row['target']}}}}},
            {'AllowFunnel': {'other.fixture.ts.net:443': True}},
        ]
        for fixture in fixtures:
            with self.subTest(fixture=fixture), self.assertRaises(ConfigError):
                access.current_proxy(fixture, 'pi.fixture.ts.net', 443)

    def test_invalid_private_schemas_return_config_errors(self):
        for value in ([], {'routes': []}, {'schema_version': 1, 'routes': [{'port': 443}]}):
            path = self.root / 'local/routes-owned.json'
            path.write_text(json.dumps(value))
            path.chmod(0o600)
            with self.subTest(value=value), self.assertRaises(ConfigError):
                access.apply_routes([self.route()])
        for value in ([], {'TCP': []}, {'Foreground': {'session': {'Web': []}}},
                      {'TCP': {'443': {}}}, {'Web': {'pi.fixture.ts.net:443': {'Handlers': {'/': None}}}}):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                access.current_proxy(value, 'pi.fixture.ts.net', 443)
        self.assertEqual(self.mutations(), [])

    def test_verify_sources_rejects_actual_wildcard_binding(self):
        observed = {'running': True, 'network': 'bridge', 'ports': {'80/tcp': [{'HostIp': '0.0.0.0', 'HostPort': '8080'}]}}
        with patch.object(access, 'run_compose', return_value=SimpleNamespace(stdout='b' * 64)), patch.object(access, 'docker', return_value=SimpleNamespace(stdout=json.dumps(observed))):
            with self.assertRaisesRegex(ConfigError, 'Running source bindings'):
                access.verify_sources([self.route()], model=model())
        self.assertEqual(self.mutations(), [])

    def test_extra_bindings_block_publication_even_with_the_expected_loopback(self):
        expected = {'HostIp': '127.0.0.1', 'HostPort': '8080'}
        bindings = {'8080/tcp': [expected], '4400/tcp': None}
        def inspect(*args):
            return SimpleNamespace(stdout=json.dumps(dict(running=True, network='bridge', ports=bindings)))
        with patch.object(access, 'run_compose', return_value=SimpleNamespace(stdout='a' * 64)), \
                patch.object(access, 'docker', side_effect=inspect):
            access.verify_sources([self.route()], model=model())
            for extra in ({'8080/tcp': [expected, {'HostIp': '192.0.2.10', 'HostPort': '9301'}]},
                          {'8080/udp': [expected]}, {'8081/tcp': [expected]}, {'8080/tcp': [expected, expected]},
                          {'8080/tcp': []}, {'8081/tcp': [{'HostIp': '::', 'HostPort': '9999'}]}):
                with self.subTest(extra=extra), patch.dict(bindings, extra), self.assertRaisesRegex(ConfigError, 'source bindings'):
                    access.verify_sources([self.route()], model=model())
        self.assertEqual(self.mutations(), [])

    def test_rollback_reloads_selected_bindings_before_republishing(self):
        row = self.route()
        bindings = {'8080/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '8080'}]}
        def compose(*args):
            if args == ('config', '--format', 'json'):
                return SimpleNamespace(stdout=json.dumps(model()))
            self.assertEqual(args, ('ps', '--quiet', 'homer'))
            return SimpleNamespace(stdout='a' * 64)
        def inspect(*args):
            if args[0] == 'inspect':
                return SimpleNamespace(stdout=json.dumps(dict(running=True, ports=bindings)))
            return self.docker(*args)
        with patch('service_config.check_docker_versions'), patch.object(access, 'run_compose', side_effect=compose), \
                patch.object(access, 'docker', side_effect=inspect):
            with patch.dict(bindings, {'8444/tcp': [{'HostIp': '0.0.0.0', 'HostPort': '9301'}]}), self.assertRaises(ConfigError):
                access.undo_module_routes('disable', [(row, True)])
            self.assertEqual(self.mutations(), [])
            access.undo_module_routes('disable', [(row, True)])
            self.assertEqual(len(self.mutations()), 1)

    def test_unknown_module_action_makes_no_external_calls(self):
        fake = SimpleNamespace(catalog=lambda: {'known': {'services': ['homer']}})
        with patch.dict(sys.modules, {'modules': fake}):
            for action, values in [('unknown', ['known']), ('disable', ['unknown'])]:
                with self.subTest(action=action), self.assertRaises(ConfigError):
                    access.module_routes(action, values)
        self.assertEqual(self.calls, [])

    def test_cli_prints_redacted_config_error_and_enroll_unenroll_homer_workflows(self):
        import contextlib
        import io
        stderr = io.StringIO()
        with patch.object(access, 'reject_root'), patch.object(access, 'load_env', return_value={}), \
                patch.object(access, 'run_compose', return_value=SimpleNamespace(stdout='{"services":{"homer":{}}}')), \
                contextlib.redirect_stderr(stderr):
            self.assertEqual(access.main(['plan']), 1)
        self.assertIn('Set TAILNET_HOSTNAME', stderr.getvalue())
        with patch.object(access, 'reject_root'):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(access.main(['enroll', 'uptime-kuma', '--dry-run']), 0)
            self.assertFalse((self.root / 'local/access-enrollment.json').exists())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(access.main(['enroll', 'uptime-kuma']), 0)
            enrollment_file = self.root / 'local/access-enrollment.json'
            self.assertEqual(enrollment_file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(enrollment_file.read_text()), {'services': ['uptime-kuma']})
            self.write_owned([self.route('uptime-kuma', 8444, 3001)])
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(access.main(['unenroll', 'uptime-kuma']), 1)
            self.assertIn('remove --services', err.getvalue())
            (self.root / 'local/routes-owned.json').unlink()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(access.main(['unenroll', 'uptime-kuma']), 0)
            self.assertEqual(json.loads(enrollment_file.read_text()), {'services': []})
        model = {'services': {'homer': {'ports': [{'host_ip': '127.0.0.1', 'published': '8080'}]},
                              'freshrss': {'ports': [{'host_ip': '127.0.0.1', 'published': '8082'}]}}}
        out = io.StringIO()
        with patch.object(access, 'load_env', return_value={'TAILNET_HOSTNAME': 'pi.fixture.ts.net'}), \
                patch.object(access, 'run_compose', return_value=SimpleNamespace(stdout=json.dumps(model))), \
                contextlib.redirect_stdout(out):
            self.assertEqual(access.main(['homer', '--yaml']), 0)
        self.assertIn('https://pi.fixture.ts.net:8450/', out.getvalue())
        self.assertIn('/assets/home-help.pdf#page=7', out.getvalue())


if __name__ == '__main__':
    unittest.main()
