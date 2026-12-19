"""Disposable media credentials and state. No network or live Compose calls."""
import base64
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import modules
import service_config as config
from lib.config import ConfigError


class MediaConfigTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='media config ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        root = patch.object(config, 'ROOT', self.root)
        root.start()
        self.addCleanup(root.stop)
        self.env = {'PUID': str(os.getuid()), 'PGID': str(os.getgid()), 'MEDIA_WIREGUARD_ADDRESSES': '10.64.0.2/32'}
        self.target = self.root / 'torrserver/config'
        self.model = {'services': {
            'media-vpn': {'secrets': [{'source': 'media_wireguard_private_key'}]},
            'media-gateway': {'secrets': ['media_owner_auth', 'media_player_auth']},
            'torrserver': {'volumes': [{'type': 'bind', 'source': str(self.target)}]},
        }, 'secrets': {}}
        self.key = self.secret('media_wireguard_private_key', base64.b64encode(b'm' * 32))
        self.owner = self.secret('media_owner_auth', b'owner:$6$fixture$' + b'A' * 86 + b'\n')
        self.player = self.secret('media_player_auth', b'player:$6$fixture$' + b'B' * 86)

    def secret(self, name, value):
        path = self.root / name
        path.write_bytes(value)
        path.chmod(0o600)
        self.model['secrets'][name] = {'file': name}
        return path

    def test_runtime_requires_private_files_but_static_and_inactive_skip_them(self):
        config.validate_service_secrets(self.env, self.model)
        self.player.chmod(0o644)
        with patch.object(modules, 'catalog', return_value={}):
            def render(*args, **kwargs):
                return self.model
            with self.assertRaisesRegex(ConfigError, '0600'):
                modules.validate([], env_override=self.env, model_loader=render)
            modules.validate([], env_override=self.env, model_loader=render, runtime_checks=False)
        config.validate_service_secrets({}, {'services': {'homer': {}}, 'secrets': self.model['secrets']})

    def test_invalid_addresses_and_keys_are_redacted_and_preserved(self):
        for address in ('10.64.0.2', '10.64.0.2/24', '10.64.0.2/32,10.64.0.3/32', 'fd00::2/128',
                        '0.0.0.0/32', '127.0.0.1/32', '224.0.0.1/32', 'invalid'):
            with self.subTest(address=address), self.assertRaisesRegex(ConfigError, 'IPv4 /32'):
                config.validate_service_secrets({**self.env, 'MEDIA_WIREGUARD_ADDRESSES': address}, self.model)
        for content in (b'invalid-fixture-key', base64.b64encode(b'm' * 31)):
            self.key.write_bytes(content)
            with self.assertRaises(ConfigError) as exc:
                config.validate_service_secrets(self.env, self.model)
            self.assertNotIn(content.decode(), str(exc.exception))
            self.assertEqual(self.key.read_bytes(), content)

    def test_distinct_vpn_devices_even_when_key_files_differ(self):
        self.env['GLUETUN_WIREGUARD_KEY_FILE'] = './' + self.key.name
        with self.assertRaisesRegex(ConfigError, 'own Mullvad device'):
            config.validate_service_secrets(self.env, self.model)
        self.env['GLUETUN_WIREGUARD_KEY_FILE'] = './browser_wireguard_private_key'
        config.validate_service_secrets(self.env, self.model)  # Inactive, file absent.
        self.env['WIREGUARD_ADDRESSES'] = '10.64.0.2/24'
        with self.assertRaisesRegex(ConfigError, 'own Mullvad device'):
            config.validate_service_secrets(self.env, self.model)
        self.env['WIREGUARD_ADDRESSES'] = '10.64.0.3/32'
        self.model['services']['gluetun'] = {'secrets': ['browser_wireguard_private_key']}
        browser = self.secret('browser_wireguard_private_key', self.key.read_bytes() + b'\n')
        with self.assertRaisesRegex(ConfigError, 'own Mullvad device'):
            config.validate_service_secrets(self.env, self.model)
        browser.write_bytes(base64.b64encode(b'b' * 32))
        config.validate_service_secrets(self.env, self.model)

    def test_auth_rejects_wrong_role_extra_users_cleartext_and_reused_hashes(self):
        original = self.owner.read_bytes()
        for content in (self.player.read_bytes(), original + self.player.read_bytes(), b'owner:private-fixture',
                        original[:-2], b'owner:$6$bad salt$' + b'C' * 86, self.player.read_bytes().replace(b'player:', b'owner:')):
            self.owner.write_bytes(content)
            with self.assertRaises(ConfigError) as exc:
                config.validate_service_secrets(self.env, self.model)
            self.assertNotIn(content.split(b':', 1)[1].decode(), str(exc.exception))
            self.assertEqual(self.owner.read_bytes(), content)

    def test_gateway_reads_auth_as_nonroot_service_owner(self):
        with self.assertRaisesRegex(ConfigError, 'PUID'):
            config.validate_service_secrets({**self.env, 'PUID': str(os.getuid() + 1)}, self.model)
        for service in ('media-gateway', 'torrserver'):
            for key in ('PUID', 'PGID'):
                with self.subTest(service=service, key=key), self.assertRaisesRegex(ConfigError, 'non-root'):
                    config.validate_services({'PUID': '1000', 'PGID': '1000', key: '0'}, [service])

    def test_new_state_private_existing_state_never_repaired(self):
        config.prepare_bind_directories(self.model, self.env)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o700)
        with self.assertRaisesRegex(ConfigError, 'config owner'):
            config.prepare_bind_directories(self.model, {**self.env, 'PUID': str(os.getuid() + 1)})
        self.target.chmod(0o755)
        with self.assertRaisesRegex(ConfigError, '0700'):
            config.prepare_bind_directories(self.model, self.env)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o755)

    def test_symlink_parent_cannot_redirect_state_creation(self):
        self.target.parent.symlink_to(self.root)
        with self.assertRaisesRegex(ConfigError, 'symlink'):
            config.prepare_bind_directories(self.model, self.env)
        self.assertFalse((self.root / 'config').exists())


if __name__ == '__main__':
    unittest.main()
