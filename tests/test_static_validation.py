"""Static checks validate real Compose fragments using only dummy configuration."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from lib import config
import modules
import validate as static_validation


@unittest.skipUnless(shutil.which('docker'), 'Docker Compose unavailable for read-only static model fixtures')
class StaticModelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='static module fixture ')
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(patch.stopall)
        for module in (config, modules, static_validation):
            patch.object(module, 'ROOT', self.root).start()
        (self.root / 'modules/reader').mkdir(parents=True)
        (self.root / 'local').mkdir()
        (self.root / '.env').write_text('NOT_VALID_DOTENV_AND_MUST_NEVER_BE_PARSED\n')
        (self.root / 'local/selection.json').write_text('INVALID_PRIVATE_SELECTION\n')
        (self.root / 'local/storage.json').write_text('INVALID_PRIVATE_STORAGE\n')
        (self.root / '.env.example').write_text('COMPOSE_PROJECT_NAME=example\nREADER_PASSWORD=\n')
        (self.root / 'config').mkdir()
        self.core = {'services': {
            'homer': {'image': 'alpine:3.23', 'volumes': ['./assets:/www/assets']},
            'pihole': {'image': 'alpine:3.23', 'network_mode': 'host',
                       'environment': {'FTLCONF_webserver_port': '127.0.0.1:8081', 'FTLCONF_dns_listeningMode': 'local'}},
            'tailscale': {'image': 'alpine:3.23', 'network_mode': 'host',
                          'environment': {'TS_ENABLE_HEALTH_CHECK': 'true', 'TS_LOCAL_ADDR_PORT': '127.0.0.1:9002'}}}}
        self.policy = {'schema_version': 1, 'services': {'pihole': [], 'tailscale': [],
            'homer': [{'target': '/www/assets', 'kind': 'essential', 'consistency': 'stop'}]}}
        self.metadata = {'schema_version': 1, 'id': 'reader', 'description': 'Reading fixture',
                         'services': ['reader'], 'requires': [], 'secrets': ['READER_PASSWORD'],
                         'access': [{'service': 'reader', 'title': 'Reader', 'https_port': 8450, 'scheme': 'http', 'path': '/', 'auth': 'application'}],
                         'state': [{'service': 'reader', 'target': '/data', 'kind': 'essential', 'consistency': 'stop'}]}
        self.model = {'services': {'reader': {'image': 'alpine:3.23',
                                             'environment': {'READER_PASSWORD': '${READER_PASSWORD}'},
                                             'ports': ['127.0.0.1:18080:8080'],
                                             'volumes': ['/nonexistent-static-device/reader:/data']}}}
        self.write()
        self.private_reader = patch.object(modules, 'load_env', side_effect=AssertionError('Static validation read private .env')).start()
        self.storage_reader = patch.object(modules, 'validate_storage', side_effect=AssertionError('Static validation inspected host storage')).start()
        self.private_selection = patch.object(modules, 'selected', side_effect=AssertionError('Static validation read private selection')).start()

    def write(self):
        (self.root / 'docker-compose.yaml').write_text(json.dumps(self.core))
        (self.root / 'config/state-policy.json').write_text(json.dumps(self.policy))
        (self.root / 'modules/reader/module.json').write_text(json.dumps(self.metadata))
        (self.root / 'modules/reader/compose.yaml').write_text(json.dumps(self.model))

    def test_real_compose_uses_dummy_credentials_and_skips_private_state(self):
        with patch.dict(os.environ, {'READER_PASSWORD': 'SYNTHETIC-PRODUCTION-SECRET'}):
            model = static_validation.validate_models()
        self.assertEqual(model['services']['reader']['environment']['READER_PASSWORD'], 'dummy-reader_password')
        self.assertNotIn('SYNTHETIC-PRODUCTION-SECRET', json.dumps(model))
        self.private_reader.assert_not_called()
        self.storage_reader.assert_not_called()
        self.private_selection.assert_not_called()

    def test_bare_dollar_variable_cannot_inherit_ambient_private_values(self):
        self.model['services']['reader']['environment']['EXTRA'] = '$UNLISTED_SETTING'
        self.write()
        with patch.dict(os.environ, {'UNLISTED_SETTING': 'SYNTHETIC-AMBIENT-SECRET'}):
            model = static_validation.validate_models()
        self.assertEqual(model['services']['reader']['environment']['EXTRA'], '')

    def test_compose_valid_unclassified_state_is_rejected(self):
        self.metadata['state'][0]['target'] = '/wrong-data-target'
        self.write()
        with self.assertRaisesRegex(config.ConfigError, 'classify every writable'):
            static_validation.validate_models()

    def test_core_unclassified_and_duplicate_state_rejected_with_dummy_inputs(self):
        self.core['services']['homer']['volumes'].append('./example:/unclassified')
        self.write()
        with self.assertRaisesRegex(config.ConfigError, 'classify every writable'):
            static_validation.validate_models()
        self.core['services']['homer']['volumes'].pop()
        self.policy['services']['homer'] *= 2
        self.write()
        with self.assertRaisesRegex(config.ConfigError, 'unique'):
            static_validation.validate_models()

    def test_host_mode_listener_drift_rejected(self):
        for service, key in [('pihole', 'FTLCONF_webserver_port'), ('tailscale', 'TS_LOCAL_ADDR_PORT')]:
            values = self.core['services'][service]['environment']
            with self.subTest(service=service), patch.dict(values, {key: '127.0.0.1:8120'}):
                self.write()
                with self.assertRaisesRegex(config.ConfigError, 'loopback'):
                    static_validation.validate_models()
        with patch.dict(self.core['services']['pihole']['environment'], {'FTLCONF_ntp_ipv4_active': 'true'}):
            self.write()
            with self.assertRaisesRegex(config.ConfigError, 'NTP'):
                static_validation.validate_models()

    def test_compose_valid_hidden_service_is_rejected(self):
        self.model['services']['undeclared-service'] = {'image': 'alpine:3.23'}
        self.write()
        with self.assertRaisesRegex(config.ConfigError, 'ownership differs'):
            static_validation.validate_models()

    def test_compose_valid_unsafe_listener_is_rejected(self):
        self.model['services']['reader']['ports'] = ['0.0.0.0:18080:8080']
        self.write()
        with self.assertRaisesRegex(config.ConfigError, 'loopback'):
            static_validation.validate_models()

    def test_file_secret_inputs_are_dummy_temporary_files(self):
        self.metadata['secrets'] = ['READER_KEY_FILE']
        self.model['services']['reader']['environment'] = {}
        self.model['services']['reader']['secrets'] = ['reader-key']
        self.model['secrets'] = {'reader-key': {'file': '${READER_KEY_FILE}'}}
        self.write()
        model = static_validation.validate_models()
        source = Path(model['secrets']['reader-key']['file'])
        self.assertIn('home-pi-validate-', str(source))
        self.assertFalse(source.exists(), 'Temporary dummy secrets must be cleaned up')
        self.private_reader.assert_not_called()
        self.storage_reader.assert_not_called()


if __name__ == '__main__':
    unittest.main()
