"""Walk a synthetic Pi through setup. Never invoke a package manager, Docker, DNS or SSH."""
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import access
import configure
import doctor
import guide
import modules
import update
from lib import config, selection


class GuideTests(unittest.TestCase):
    password = 'only-for-local-tests-123'
    revision = 'b' * 40

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.path = self.root / '.env'

        def mock(*args, **kwargs):
            return stack.enter_context(patch.object(*args, **kwargs))

        self.entries = modules.catalog()
        for module in (guide, config, selection, configure, modules, doctor, update, access):
            mock(module, 'ROOT', self.root)
        mock(modules, 'catalog', return_value=self.entries)
        self.output = io.StringIO()
        for stream in ('stdin', 'stdout', 'stderr'):
            mock(sys, stream, self.output)
        self.tty = mock(self.output, 'isatty', return_value=True)
        stack.enter_context(patch.dict(os.environ, {}, clear=True))
        self.ask = stack.enter_context(patch('builtins.input', return_value='y'))
        self.hidden = mock(guide.getpass, 'getpass', return_value=self.password)
        self.commands = mock(subprocess, 'run', side_effect=self.command)
        self.installed = []
        self.published = []
        self.engine = mock(guide, 'docker', side_effect=self.docker)
        mock(guide.setup, 'platform_check')
        mock(guide.shutil, 'which', return_value='/bin/fake')
        mock(guide, 'check_docker_versions')
        mock(update, 'clean_commit', return_value=self.revision)
        mock(update, 'selected_model', side_effect=self.model)
        mock(guide.backup, 'state_policy')
        mock(guide.backup, 'inventory', side_effect=self.records)
        self.probes = mock(doctor, 'collect', return_value=[
            doctor.check('tailscale.enrollment', 'NEEDS_CONFIGURATION', 'pending'),
            doctor.check('dns.configuration', 'NEEDS_CONFIGURATION', 'pending')])
        self.query = mock(doctor, 'dns_query', side_effect=self.dns_query)
        self.node = mock(guide.node_setup, 'ensure_node', side_effect=self.sign_in)
        self.logins = mock(guide.media_check, 'verify_logins')
        self.audit = mock(access, 'audit_routes', side_effect=self.routes)
        self.apply = mock(access, 'apply_routes', side_effect=self.publish)
        mock(access, 'verify_media_listener')
        mock(modules, 'plan', side_effect=lambda enable: {
            'service_changes': {'enable': self.entries[enable]['services'], 'disable': []}})
        self.real_change = modules.change
        self.change = mock(modules, 'change', side_effect=self.enable)

    def docker(self, command, *args, **kwargs):
        self.assertIn(command, ('version', 'ps'))
        return subprocess.CompletedProcess(args, 0, '\n'.join(self.installed))

    def model(self):
        names = modules.CORE + list(modules.metadata_for_services())
        ports = {'freshrss': 8082, 'home-assistant': 8123}
        services = {name: {'image': name, 'ports': [{'host_ip': '127.0.0.1', 'published': ports.get(name, 9000 + i)}]}
                    for i, name in enumerate(names)}
        services['pihole']['environment'] = {'FTLCONF_webserver_port': '127.0.0.1:8081',
                                              'FTLCONF_dns_listeningMode': 'local'}
        return {'services': services}

    def records(self, model, names, project, policy):
        return [dict(service=name, image_reference=name, image_id=name, was_running=True) for name in names]

    def deploy(self):
        self.installed = list(self.model()['services'])
        update.save_deployment({'schema_version': 1, 'services': {
            name: dict(source_commit=self.revision, image_id=name) for name in self.installed}})

    def command(self, argv, *, cwd, **kwargs):
        self.assertEqual(cwd, self.root)
        if argv[0] == sys.executable:
            self.assertEqual(argv[1:], ['-B', str(self.root / 'modules/media/setup.py')])
            config.atomic_write(self.path, self.path.read_bytes() + b'MEDIA_DEVICE=test\n')
        else:
            self.assertEqual(argv[0], str(self.root / 'pi'))
            self.assertIn(argv[1], ('install-deps', 'validate', 'pull', 'start'))
            if argv[1] == 'start':
                self.deploy()
                return subprocess.CompletedProcess(argv, 1)  # First sign-in is pending.
        return subprocess.CompletedProcess(argv, 0)

    def enable(self, *, enable, require_unenrolled):
        self.assertTrue(require_unenrolled)
        modules._write_selection([*modules.selected(), enable])
        self.deploy()
        return {'status': 'PASS'}

    def sign_in(self, confirm):
        if 'TAILNET_HOSTNAME' not in config.load_env():
            config.atomic_write(self.path, self.path.read_bytes() + b'TAILNET_HOSTNAME=pi.example.ts.net\n')

    def routes(self, model, env):
        return [(row['service'], 'PASS' if row['port'] in self.published else 'SKIP', '', '')
                for row in access.desired_routes(model, env)]

    def publish(self, rows, *, model):
        for row in rows:
            if row['enrollment_required']:
                self.assertIn(row['service'], access.enrolled_services())
            self.assertNotIn(row['port'], self.published)
            self.published.append(row['port'])
        return {'status': 'PASS'}

    def dns_query(self, server, name, tcp):
        self.assertEqual(server, '127.0.0.1')
        return 'NOERROR', [{'example.com': '1.1.1.1', 'blocked.test': '0.0.0.0'}[name]]

    def test_fresh_then_pause_before_media_resume_then_reopen_completed(self):
        # Confirm core setup and the three reviewed routes. Decline all optional work.
        self.ask.side_effect = ['y', 'y', 'y', 'y', 'y', 'blocked.test', '', '']
        self.assertEqual(guide.main(['--from-mac']), 0, self.output.getvalue())
        self.assertEqual(modules.selected(), ['health'])
        self.assertEqual(self.published, [443, 8443, 8444])
        self.assertEqual(access.enrolled_services(), {'uptime-kuma'})
        self.logins.assert_not_called()
        self.assertEqual(self.query.call_count, 4)
        self.assertIn('127.0.0.1:13001', self.output.getvalue())
        self.assertEqual(config.load_env()['PIHOLE_PASSWORD'], self.password)
        self.ask.side_effect = None
        self.assertEqual(guide.main(['--from-mac']), 0, self.output.getvalue())
        self.assertEqual(self.published, [443, 8443, 8444, 8453, 8454, 8455])
        self.assertEqual(self.logins.call_args_list, [call(), call(library=True)])
        self.assertEqual([c.args[0][1:] for c in self.commands.call_args_list if c.args[0][0] != sys.executable],
                         [['validate'], ['pull'], ['start'], ['pull', 'media'], ['pull', 'anime']])
        before = self.path.read_bytes()
        mutations = (self.commands, self.change, self.ask, self.apply, self.logins, self.hidden)
        for step in mutations:
            step.reset_mock()
        self.assertEqual(guide.main([]), 0, self.output.getvalue())
        for step in mutations:
            step.assert_not_called()
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.password, self.output.getvalue())
        self.assertNotIn(self.password, str(self.commands.mock_calls))

    def test_dry_run_and_noninteractive_have_no_side_effects(self):
        self.tty.return_value = False
        self.assertEqual(guide.main(['--dry-run']), 0)
        self.assertEqual(guide.main([]), 1)
        self.assertEqual(list(self.root.iterdir()), [])
        for step in (self.commands, self.engine, self.hidden, self.ask):
            step.assert_not_called()

    def test_pausing_manual_setup_resumes_without_a_launcher(self):
        self.ask.return_value = ''
        self.assertEqual(guide.main([]), 0)
        self.assertIn('run ./pi guide again', self.output.getvalue())
        self.assertNotIn('launcher', self.output.getvalue())
        self.commands.assert_not_called()

    def test_phone_setup_stages_and_reopens_without_publishing_admin_routes(self):
        self.ask.side_effect = ['y', 'y', 'y', 'y', 'y', 'blocked.test', '', 'y', 'y', '']
        self.assertEqual(guide.main(['--from-phone']), 0, self.output.getvalue())
        self.assertEqual(self.published, [443])
        self.assertFalse(access.enrolled_services())
        self.assertIn('127.0.0.1:13001 → Pi 127.0.0.1:3001', self.output.getvalue())
        self.assertIn('127.0.0.1:18081 → Pi 127.0.0.1:8081', self.output.getvalue())
        self.assertIn('tailscale-phone-policy.example.json', self.output.getvalue())
        self.ask.side_effect = None
        self.probes.return_value = []  # Enrollment and DNS are now complete.
        self.assertEqual(guide.main(['--from-phone']), 0, self.output.getvalue())
        self.assertEqual(self.published, [443, 8453, 8454, 8455])
        self.assertEqual(access.enrolled_services(), {'media-gateway', 'torrserver', 'anime-gateway'})
        self.assertNotIn('Mac', self.output.getvalue())
        self.assertEqual(self.logins.call_args_list, [call(), call(library=True)])
        self.commands.reset_mock()
        self.apply.reset_mock()
        self.ask.reset_mock()
        self.assertEqual(guide.main(['--from-phone']), 0, self.output.getvalue())
        self.commands.assert_not_called()
        self.apply.assert_not_called()
        self.ask.assert_not_called()

    def test_phone_setup_needs_both_login_and_tunnel_closure_confirmations(self):
        configure.configure(guide.PROJECT)
        self.deploy()
        self.ask.side_effect = ['']
        self.assertEqual(guide.main(['--from-phone']), 0)
        self.query.assert_not_called()
        self.apply.assert_not_called()
        self.ask.side_effect = ['y', 'y', 'blocked.test', '', '']
        self.assertEqual(guide.main(['--from-phone']), 0)
        self.assertEqual(self.query.call_count, 4)
        self.apply.assert_not_called()
        self.assertFalse(access.enrolled_services())
        self.assertIn('close temporary forwards', self.output.getvalue())

    def test_phone_rejects_existing_or_new_admin_routes_before_publication(self):
        configure.configure(guide.PROJECT)
        self.sign_in(None)
        self.deploy()
        before = self.path.read_bytes()
        for port in (8443, 8444):
            self.published = [port]
            self.assertEqual(guide.main(['--from-phone']), 1)
            self.assertEqual(self.published, [port])
        self.ask.assert_not_called()
        self.published = [443]
        self.probes.return_value = []
        self.ask.side_effect = lambda prompt: self.published.append(8443) or 'y'
        modules._write_selection(['health', 'media'])
        self.deploy()
        with self.assertRaisesRegex(config.ConfigError, 'unpublished'):
            guide.publish(self.model(), ['media-gateway'], 'policy', from_phone=True)
        self.assertEqual(self.path.read_bytes(), before)
        self.apply.assert_not_called()
        self.assertFalse(access.enrolled_services())

    def test_phone_stops_for_saved_admin_routes_before_installing_packages(self):
        configure.configure(guide.PROJECT)
        self.sign_in(None)
        self.deploy()
        admin = [row for row in access.desired_routes(self.model(), config.load_env())
                 if row['service'] == 'pihole']
        record = self.root / 'local/routes-owned.json'
        original = json.dumps({'schema_version': 1, 'routes': admin}).encode()
        config.atomic_write(record, original)
        guide.shutil.which.return_value = None
        self.assertEqual(guide.main(['--from-phone']), 1)
        self.assertIn('unpublished', self.output.getvalue())
        self.assertEqual(record.read_bytes(), original)
        self.commands.assert_not_called()
        self.node.assert_not_called()
        self.apply.assert_not_called()

    def test_phone_flags_are_mutually_exclusive_and_preview_is_offline(self):
        self.tty.return_value = False
        self.assertEqual(guide.main(['--dry-run', '--from-phone']), 0)
        self.assertIn('phone SSH forwards', self.output.getvalue())
        with self.assertRaises(SystemExit) as stopped:
            guide.main(['--from-phone', '--from-mac'])
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(list(self.root.iterdir()), [])
        self.engine.assert_not_called()
        self.commands.assert_not_called()

    def phone_core(self):
        configure.configure(guide.PROJECT)
        self.sign_in(None)
        config.append_missing(config.load_env(), {'DNS_PROBE_SERVER': '127.0.0.1',
                                                   'DNS_BLOCK_TEST_NAME': 'blocked.test',
                                                   'DNS_BLOCK_TEST_ADDRESS': '0.0.0.0'})
        self.deploy()
        self.published = [443]
        self.probes.return_value = []

    def test_app_preview_is_offline_phone_only_and_needs_an_existing_installation(self):
        for app in ('reading', 'home'):
            args = ['--from-phone', '--add', app]
            self.assertEqual(guide.main([*args, '--dry-run']), 0)
            self.assertIn(guide.PHONE_APPS[app][1], self.output.getvalue())
            self.assertEqual(guide.main(args), 1)
        for args in (['--add', 'reading'], ['--from-mac', '--add', 'home'], ['--from-phone', '--add', 'files'],
                     ['--from-phone', '--add', 'reading', '--add', 'home']):
            with self.assertRaises(SystemExit):
                guide.main(args)
        self.assertEqual(list(self.root.iterdir()), [])
        for step in (self.commands, self.engine, self.ask, self.change, self.apply):
            step.assert_not_called()

    def test_phone_chat_only_after_library_and_never_publishes_a_route(self):
        args = ['--from-phone', '--add', 'chat']
        with patch.object(guide.chat_model, 'prepare') as prepare:
            self.assertEqual(guide.main([*args, '--dry-run']), 0)
            self.assertEqual(list(self.root.iterdir()), [])
            self.phone_core()
            self.assertEqual(guide.main(args), 1)
            prepare.assert_not_called()
            self.assertEqual(guide.main(['--from-phone']), 0)
            self.assertNotIn('chat', modules.selected())
            self.assertEqual(self.published, [443, 8453, 8454, 8455])
            self.published.remove(8455)
            self.assertEqual(guide.main(args), 1)
            self.published.append(8455)
            prepare.assert_not_called()
            self.ask.return_value = 'n'
            self.assertEqual(guide.main(args), 0)
            prepare.assert_not_called()
            self.ask.return_value = 'y'
            self.apply.reset_mock()
            self.assertEqual(guide.main(args), 0, self.output.getvalue())
            self.assertIn('chat', modules.selected())
            self.assertEqual(guide.main(args), 0)
            prepare.assert_called_once_with(self.root)
            self.apply.assert_not_called()

    def test_phone_app_requires_verified_home_and_never_repairs_core_implicitly(self):
        self.phone_core()
        args = ['--from-phone', '--add', 'reading']
        for routes in ([], [443, 8443], [443, 8444]):
            self.published = routes
            self.assertEqual(guide.main(args), 1)
        self.published = [443]
        self.probes.return_value = [doctor.check('dns.configuration', 'NEEDS_CONFIGURATION', 'pending')]
        self.assertEqual(guide.main(args), 1)
        self.probes.return_value = []
        with patch.object(guide.shutil, 'which', return_value=None):
            self.assertEqual(guide.main(args), 1)
        with patch.object(update, 'clean_commit', return_value='c' * 40):
            self.assertEqual(guide.main(args), 1)
        self.assertEqual(modules.selected(), ['health'])
        for step in (self.commands, self.ask, self.change, self.apply, self.node, self.logins):
            step.assert_not_called()

    def test_phone_app_rechecks_core_after_pull_before_enabling(self):
        self.phone_core()

        def pull(argv, **kwargs):
            self.assertEqual(argv[1:], ['pull', 'reading'])
            self.published.append(8444)
            return subprocess.CompletedProcess(argv, 0)

        self.commands.side_effect = pull
        self.assertEqual(guide.main(['--from-phone', '--add', 'reading']), 1)
        self.change.assert_not_called()
        self.apply.assert_not_called()

    def test_phone_media_stops_if_home_disappears_during_download(self):
        self.phone_core()
        config.append_missing(config.load_env(), {'MEDIA_DEVICE': 'test'})

        def pull(argv, **kwargs):
            self.assertEqual(argv[1:], ['pull', 'media'])
            self.published.remove(443)
            return subprocess.CompletedProcess(argv, 0)

        self.commands.side_effect = pull
        self.assertEqual(guide.main(['--from-phone']), 1)
        self.assertIn('Complete Home access', self.output.getvalue())
        self.change.assert_not_called()
        self.apply.assert_not_called()

    def test_phone_reading_pauses_for_authentication_tunnel_close_and_policy(self):
        self.phone_core()
        args = ['--from-phone', '--add', 'reading']
        before = self.path.read_bytes()
        for answers in (['y', 'y', ''], ['y', ''], ['y', 'y', '']):
            self.ask.side_effect = answers
            self.assertEqual(guide.main(args), 0, self.output.getvalue())
            self.assertFalse(access.enrolled_services())
            self.assertEqual(self.published, [443])
            self.assertIn('./pi guide --from-phone --add reading again', self.output.getvalue())
        self.assertIn('Phone 127.0.0.1:18082 → Pi 127.0.0.1:8082', self.output.getvalue())
        self.assertIn('SQLite', self.output.getvalue())
        self.ask.side_effect = None
        self.assertEqual(guide.main(args), 0)
        self.ask.reset_mock()
        self.assertEqual(guide.main(args), 0)
        self.ask.assert_not_called()
        self.assertIn('https://pi.example.ts.net:8450/', self.output.getvalue())
        self.assertEqual(access.enrolled_services(), {'freshrss'})
        self.assertEqual(self.published, [443, 8450])
        self.commands.assert_called_once_with([str(self.root / 'pi'), 'pull', 'reading'], cwd=self.root)
        self.change.assert_called_once_with(enable='reading', require_unenrolled=True)
        self.apply.assert_called_once()
        self.logins.assert_not_called()
        self.assertEqual(before, self.path.read_bytes())
        with self.assertRaises(config.ConfigError):
            guide.standard()  # Phone extras do not expand the Mac guide's supported selection.
        self.assertEqual(guide.main(['--from-phone']), 0)  # Adding Media later still works.
        self.assertEqual(self.published, [443, 8450, 8453, 8454, 8455])

    def test_phone_home_assistant_requires_observed_stable_proxy_and_preserves_media(self):
        self.phone_core()
        self.assertEqual(guide.main(['--from-phone']), 0)
        self.assertEqual(guide.main(['--from-phone', '--add', 'reading']), 0)
        before = [443, 8453, 8454, 8455, 8450]
        self.assertEqual(self.published, before)
        self.commands.reset_mock()
        self.change.reset_mock()
        self.logins.reset_mock()
        args = ['--from-phone', '--add', 'home']
        peer = '172.18.0.1'
        peers = iter(['bad\nvalue', '0.0.0.0', peer, peer, '172.19.0.1', peer, peer])

        def inspect(command, *args, **kwargs):
            if command == 'network':
                self.assertEqual(args, ('inspect', '--format', '{{(index .IPAM.Config 0).Gateway}}', 'home-pi_home'))
                self.assertEqual(kwargs['timeout'], 10)
                return subprocess.CompletedProcess(args, 0, next(peers) + '\n')
            return self.docker(command, *args, **kwargs)

        self.engine.side_effect = inspect
        self.assertEqual(guide.main(args), 1)
        self.assertEqual(guide.main(args), 1)
        self.assertNotIn('bad\nvalue', self.output.getvalue())
        self.ask.side_effect = ['']  # Decline trust confirmation.
        self.assertEqual(guide.main(args), 0)
        self.assertIn('Phone 127.0.0.1:18123 → Pi 127.0.0.1:8123', self.output.getvalue())
        self.assertIn('trusted_proxies', self.output.getvalue())
        self.assertIn(peer, self.output.getvalue())
        self.ask.side_effect = None
        self.assertEqual(guide.main(args), 1)  # Gateway changed during confirmation.
        self.assertNotIn('home-assistant', access.enrolled_services())
        self.assertEqual(self.published, before)
        self.assertEqual(guide.main(args), 0, self.output.getvalue())
        self.ask.reset_mock()
        self.assertEqual(guide.main(args), 0)
        self.assertEqual(guide.main(['--from-phone']), 0)
        self.assertEqual(self.published, [*before, 8451])
        self.assertEqual(access.enrolled_services(), {'media-gateway', 'torrserver', 'anime-gateway',
                                                    'freshrss', 'home-assistant'})
        self.commands.assert_called_once_with([str(self.root / 'pi'), 'pull', 'home'], cwd=self.root)
        self.change.assert_called_once_with(enable='home', require_unenrolled=True)
        self.ask.assert_not_called()
        self.logins.assert_not_called()

    def test_phone_policy_preserves_tested_grants_and_denials_without_the_mac(self):
        # The personal policy is tested against every declared app in test_access.py.
        folder = Path(__file__).resolve().parents[1] / 'config'
        expected = json.loads((folder / 'tailscale-personal-policy.example.json').read_text())
        del expected['hosts']['owner-mac']
        expected['grants'] = [g for g in expected['grants'] if 'owner-mac' not in g['src']]
        expected['tests'] = [t for t in expected['tests'] if t['src'] != 'owner-mac']
        self.assertEqual(json.loads((folder / 'tailscale-phone-policy.example.json').read_text()), expected)

    def test_install_and_elevation_are_separate_decisions(self):
        guide.shutil.which.return_value = None
        self.ask.side_effect = ['', 'y', '']
        with self.assertRaises(guide.Paused):
            guide.host()
        self.commands.assert_not_called()
        self.engine.side_effect = None
        self.engine.return_value = subprocess.CompletedProcess([], 1)
        with self.assertRaises(guide.Paused):
            guide.host()
        self.commands.assert_called_once_with([str(self.root / 'pi'), 'install-deps', '--with-docker'], cwd=self.root)
        self.assertNotIn('PI_DOCKER_SUDO', os.environ)
        self.assertFalse(self.path.exists())

    def test_confirmed_owner_can_authenticate_docker_on_key_only_pi(self):
        self.engine.side_effect = None
        self.engine.return_value = subprocess.CompletedProcess([], 1)
        self.commands.side_effect = None
        guide.host(from_phone=True)
        self.commands.assert_called_once_with(['/usr/bin/sudo', '-v'], check=True, timeout=90)
        self.assertEqual(os.environ['PI_DOCKER_SUDO'], '1')

    def test_invalid_or_unconfirmed_password_preserves_configuration(self):
        for values in (['too-short'] * 2, [self.password, 'different']):
            self.hidden.side_effect = values
            with self.assertRaises(config.ConfigError):
                guide.start()
            self.assertFalse(self.path.exists())
        configure.configure(guide.PROJECT)
        before = self.path.read_bytes()
        with self.assertRaises(config.ConfigError):
            configure.configure(guide.PROJECT, new_password=self.password)
        self.assertEqual(self.path.read_bytes(), before)
        self.commands.assert_not_called()

    def test_start_needs_a_deployment_record_even_if_doctor_is_pending(self):
        self.commands.side_effect = None
        self.commands.return_value = subprocess.CompletedProcess([], 0)
        self.assertEqual(guide.main([]), 1)
        self.node.assert_not_called()
        self.assertEqual(self.commands.call_args.args[0][-1], 'start')
        self.installed = ['pihole']  # Startup left a container without recording it.
        self.commands.reset_mock()
        self.assertEqual(guide.main([]), 1)
        self.commands.assert_not_called()

    def test_existing_containers_do_not_trigger_reconfiguration(self):
        self.installed = ['uptime-kuma']
        with self.assertRaises(config.ConfigError):
            guide.start()
        self.assertFalse(self.path.exists())
        self.hidden.assert_not_called()
        self.commands.assert_not_called()

    def test_resume_refuses_runtime_failure_or_different_installation(self):
        configure.configure(guide.PROJECT)
        self.deploy()
        self.probes.return_value.append(doctor.check('tailscale.enrollment', 'FAIL', 'unavailable'))
        with self.assertRaises(config.ConfigError):
            guide.start()
        self.probes.return_value.pop()
        self.installed.append('watchtower')
        with self.assertRaises(config.ConfigError):
            guide.start()
        self.installed.pop()
        with patch.object(update, 'clean_commit', return_value='c' * 40), self.assertRaises(config.ConfigError):
            guide.start()
        self.commands.assert_not_called()

    def test_route_review_rejects_changed_plan_and_conflicts_before_enrollment(self):
        configure.configure(guide.PROJECT)
        self.sign_in(None)
        self.deploy()
        self.ask.side_effect = lambda prompt: self.published.append(443) or 'y'
        with self.assertRaises(config.ConfigError):
            guide.publish(self.model(), guide.BASE, 'policy')
        self.audit.side_effect = None
        self.audit.return_value = self.routes(self.model(), config.load_env()) + [('stale', 'FAIL', '', '')]
        with self.assertRaises(config.ConfigError):
            guide.publish(self.model(), guide.BASE, 'policy')
        self.assertFalse(access.enrolled_services())
        self.apply.assert_not_called()

    def test_installation_change_during_confirmation_prevents_publication(self):
        configure.configure(guide.PROJECT)
        self.sign_in(None)
        self.deploy()
        self.ask.side_effect = lambda prompt: self.installed.append('retained-service') or 'yes'
        with self.assertRaisesRegex(config.ConfigError, 'different build'):
            guide.publish(self.model(), guide.BASE, 'policy')
        self.assertFalse(access.enrolled_services())
        self.apply.assert_not_called()

    def test_unverified_login_keeps_media_routes_closed(self):
        configure.configure(guide.PROJECT)
        self.sign_in(None)
        self.logins.side_effect = config.ConfigError('failed')
        with self.assertRaises(config.ConfigError):
            guide.media(self.model())
        self.logins.assert_called_once_with()
        self.assertFalse(access.enrolled_services())
        self.apply.assert_not_called()

    def test_new_enrollment_during_pull_stops_module_change(self):
        configure.configure(guide.PROJECT)
        self.sign_in(None)

        def pull(argv, **kwargs):
            self.assertEqual(argv[1:], ['pull', 'anime'])
            access.enroll_services(['anime-gateway'])
            return subprocess.CompletedProcess(argv, 0)

        self.commands.side_effect = pull
        modules._write_selection(['health', 'media'])
        self.change.side_effect = self.real_change
        with self.assertRaisesRegex(config.ConfigError, 'Enrollment changed'):
            guide.add_module('anime', 'Add Library?')
        self.assertEqual(modules.selected(), ['health', 'media'])
        self.apply.assert_not_called()

    def test_failed_dns_transport_and_existing_settings_are_preserved(self):
        configure.configure(guide.PROJECT)
        original = self.path.read_bytes()
        self.ask.side_effect = ['y', 'blocked.test', '']
        self.query.side_effect = lambda server, name, tcp: ('timeout', []) if tcp else self.dns_query(server, name, tcp)
        with self.assertRaises(config.ConfigError):
            guide.dns()
        self.assertEqual(self.path.read_bytes(), original)
        previous = original + b'DNS_BLOCK_TEST_NAME=retained.test\n'
        config.atomic_write(self.path, previous)
        with self.assertRaises(config.ConfigError):
            guide.dns()
        self.assertEqual(self.path.read_bytes(), previous)

    def test_edits_during_dns_probe_survive(self):
        configure.configure(guide.PROJECT)
        revised = self.path.read_bytes() + b'OWNER_CHANGED=1\n'
        self.ask.side_effect = ['y', 'blocked.test', '']

        def edited(server, name, tcp):
            if name == 'blocked.test' and tcp:
                config.atomic_write(self.path, revised)
            return self.dns_query(server, name, tcp)

        self.query.side_effect = edited
        with self.assertRaises(config.ConfigError):
            guide.dns()
        self.assertEqual(self.path.read_bytes(), revised)
