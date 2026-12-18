import sys
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import service_config as config
from lib.config import ConfigError


class ServiceConfigTests(unittest.TestCase):
    def test_remote_dns_is_opt_in_and_invalid_modes_are_refused(self):
        self.assertEqual(config.validate_dns_mode({}), 'local')
        for mode in ('all', 'ALL'):
            with self.subTest(mode=mode), self.assertRaisesRegex(ConfigError, 'ACK_REMOTE_DNS'):
                config.validate_dns_mode({'PIHOLE_LISTENING_MODE': mode})
            self.assertEqual(config.validate_dns_mode({'PIHOLE_LISTENING_MODE': mode, 'ACK_REMOTE_DNS': 'yes'}), 'all')
        for mode in ('', 'single', 'none', 'unexpected'):
            with self.subTest(mode=mode), self.assertRaisesRegex(ConfigError, 'local or all'):
                config.validate_dns_mode({'PIHOLE_LISTENING_MODE': mode, 'ACK_REMOTE_DNS': 'yes'})

    def test_core_does_not_require_optional_credentials(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(config, 'ROOT', Path(directory)):
            config.validate_services({'PIHOLE_PASSWORD': 'dummy', 'PIHOLE_DNS': '1.1.1.1'}, ['pihole', 'tailscale', 'homer'])

    def test_selected_service_requires_existing_key_and_password(self):
        with self.assertRaises(ConfigError):
            config.validate_services({}, ['speedtest-tracker'])
        with self.assertRaises(ConfigError):
            config.validate_services({'PUID': '1000', 'PGID': '1000'}, ['webtop'])

    def test_custom_dnsmasq_requires_explicit_preservation(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(config, 'ROOT', Path(directory)):
            custom = Path(directory) / 'pihole/etc-dnsmasq.d'
            custom.mkdir(parents=True)
            (custom / 'custom.conf').write_text('address=/fixture.invalid/0.0.0.0\n')
            env = {'PIHOLE_PASSWORD': 'dummy', 'PIHOLE_DNS': '1.1.1.1'}
            with self.assertRaises(ConfigError):
                config.validate_services(env, ['pihole'])
            env['PIHOLE_CUSTOM_DNSMASQ'] = 'true'
            config.validate_services(env, ['pihole'])

    def test_compose_minimum_and_major_versions(self):
        for value in ('v2.24.0', '2.39.1', 'Docker Compose version v5.1.2'):
            config.check_compose_version(value)
        for value in ('v2.23.9', '1.29.0', 'invalid'):
            with self.assertRaises(ConfigError):
                config.check_compose_version(value)

    def test_engine_checks_server_version_before_compose(self):
        for value in ('v28.0.0', '28.1.1+dfsg1-1', '29.0.2\n'):
            config.check_engine_version(value)
        for value in ('27.5.1', '28.0.0-rc.1', 'client 29.0.0', '', 'private-error'):
            with self.subTest(value=value), patch.object(config, 'docker', return_value=SimpleNamespace(stdout=value)) as docker:
                with self.assertRaisesRegex(ConfigError, 'Engine 28.0.0') as result:
                    config.check_docker_versions()
                docker.assert_called_once_with('version', '--format', '{{.Server.Version}}')
                self.assertNotIn('private-error', str(result.exception))
        with patch.object(config, 'docker', side_effect=[SimpleNamespace(stdout='28.1.0'), SimpleNamespace(stdout='v2.23.1')]):
            with self.assertRaisesRegex(ConfigError, 'Compose 2.24'):
                config.check_docker_versions()


if __name__ == '__main__':
    unittest.main()
