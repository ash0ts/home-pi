"""Synthetic lsblk snapshots and first-boot settings. Never run an imaging command."""
import base64
import json
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from lib import spare_imager
from lib.first_boot import SetupError


def onboard():
    return dict(name='mmcblk0', type='disk', tran='mmc', size=64_000_000_000, rm=False, ro=False,
                fstype=None, pttype='dos', mountpoints=[None], serial='firstcard',
                children=[dict(name='mmcblk0p1', type='part', tran=None, size=536_870_912, rm=False, ro=False,
                               fstype='vfat', pttype='dos', mountpoints=['/boot/firmware'], serial=None),
                          dict(name='mmcblk0p2', type='part', tran=None, size=63_000_000_000, rm=False, ro=False,
                               fstype='ext4', pttype='dos', mountpoints=['/'], serial=None)])


def spare(**changes):
    return {**dict(name='sda', type='disk', tran='usb', size=128_000_000_000, rm=True, ro=False,
                   fstype=None, pttype=None, mountpoints=[None], serial='SPARE0001'), **changes}


def key_blob(kind=b'ssh-ed25519', raw=bytes(range(32)), suffix=b''):
    def field(data):
        return len(data).to_bytes(4, 'big') + data
    return base64.b64encode(field(kind) + field(raw) + suffix).decode('ascii')


class SpareImagerTests(unittest.TestCase):
    login = 'owner1'
    public = 'ssh-ed25519 ' + key_blob()
    password_hash = '$6$salt$' + 'a' * 86

    def setUp(self):
        for method in ('Popen', 'run'):
            guard = patch.object(subprocess, method, side_effect=AssertionError('Unexpected external action'))
            guard.start()
            self.addCleanup(guard.stop)

    def test_only_new_raw_removable_usb_can_be_selected(self):
        for size in (16_000_000_000, 128_000_000_000, 2_000_000_000_000):
            with self.subTest(size=size):
                disk = spare(name='sdb', size=size)
                self.assertEqual(spare_imager.classify([onboard()], [disk, onboard()]), disk)

    def test_running_root_must_be_on_the_onboard_second_partition(self):
        for updates in ({'mountpoints': [None]}, {'mountpoints': ['/var']}, {'mountpoints': '/boot'}, {'name': 'sda2'},
                        {'name': 'mmcblk0p1'}, {'type': 'disk'}):
            with self.subTest(root=updates), self.assertRaises(SetupError):
                disk = onboard()
                disk['children'][1].update(updates)
                spare_imager.classify([disk], [deepcopy(disk), spare()])
        system = onboard()
        system['name'] = 'sdb'
        with self.assertRaises(SetupError):
            spare_imager.classify([system], [system, spare()])

    def test_prior_or_ambiguous_media_and_drive_changes_stop_selection(self):
        old = spare(name='sdb', serial='OLD0002')
        changed = onboard()
        changed['serial'] = 'REPLACED'
        for before, after in (
                ([], [spare()]),
                ([onboard()], [onboard()]),
                ([onboard()], [spare()]),
                ([onboard()], [changed, spare()]),
                ([onboard()], [onboard(), spare(), old]),
                ([onboard()], [onboard(), spare(), spare()]),
                ([onboard(), old], [onboard(), old, spare()]),
                ([onboard(), old], [onboard(), spare()]),
                ([onboard(), old], [onboard(), old])):
            with self.subTest(before=before, after=after), self.assertRaises(SetupError):
                spare_imager.classify(before, after)

    def test_nonblank_mounted_or_unidentified_spare_is_never_eligible(self):
        for updates in (
                {'name': 'mmcblk0'}, {'name': 'nvme0n1'}, {'name': 'sda1'}, {'name': 'sdaa'}, {'name': '../sda'},
                {'name': None}, {'serial': 123456}, {'size': '128000000000'},
                {'type': 'part'}, {'tran': 'sata'}, {'rm': False}, {'ro': True}, {'ro': None}, {'rm': '1'},
                {'size': 15_999_999_999}, {'size': 2_000_000_000_001},
                {'pttype': 'gpt'}, {'pttype': 'dos'}, {'fstype': 'vfat'}, {'fstype': 'ext4'},
                {'children': [spare(name='sda1', type='part')]}, {'mountpoints': ['/']}, {'mountpoints': [None, '/mnt']},
                {'mountpoints': None}, {'serial': ''}, {'serial': None}, {'serial': '  '},
                {'serial': 'unsafe\nother'}, {'serial': '\x1b[0m'}, {'serial': 'unknowné'}):
            with self.subTest(changed=updates), self.assertRaises(SetupError):
                spare_imager.classify([onboard()], [onboard(), spare(**updates)])
        for field in ('name', 'pttype', 'fstype', 'ro', 'rm', 'mountpoints', 'size', 'serial'):
            disk = spare()
            del disk[field]
            with self.subTest(missing=field), self.assertRaises(SetupError):
                spare_imager.classify([onboard()], [onboard(), disk])

    def test_cloud_config_uses_owner_key_without_its_comment(self):
        body = spare_imager.cloud_config(self.login, self.public + ' private-phone@example.invalid',
                                         self.password_hash)
        self.assertIsInstance(body, bytes)
        self.assertNotIn(b'private-phone', body)
        self.assertEqual(body, spare_imager.cloud_config(self.login, self.public, self.password_hash))
        # Imager supplies the cloud-config header. Require fixed YAML fields and one key.
        text = body.decode('ascii')
        self.assertNotIn('#cloud-config', text)
        self.assertIn('hostname: "homepi"\n', text)
        self.assertIn(f'user:\n  name: "{self.login}"\n', text)
        self.assertIn(f'  passwd: "{self.password_hash}"\n', text)
        self.assertIn(f'  ssh_authorized_keys:\n    - "{self.public}"\n', text)
        self.assertEqual(text.count('ssh-ed25519 '), 1)
        self.assertIn('  sudo: null\n', text)
        self.assertIn('\nssh_pwauth: false\n', text)
        self.assertIn('[ systemctl, enable, --now, ssh ]', text)

    def invalid_settings(self, *args):
        with self.assertRaises(SetupError) as failure:
            spare_imager.cloud_config(*args)
        self.assertNotIn('sensitive', str(failure.exception))
        self.assertNotIn(self.password_hash, str(failure.exception))

    def test_rejects_non_ed25519_and_malformed_or_multiline_public_keys(self):
        for key in ('', 'ssh-ed25519', 'ssh-rsa ' + key_blob(), 'ssh-ed25519 ?' + key_blob(),
                    'ssh-ed25519 ' + key_blob(kind=b'ssh-ed25518'), 'ssh-ed25519 ' + key_blob(raw=b'short'),
                    'ssh-ed25519 ' + key_blob(raw=bytes(31), suffix=b'\x00'),
                    'ssh-ed25519 ' + key_blob(suffix=b'\x00'), self.public + '\nruncmd: [sensitive]',
                    self.public + '\r\n' + self.public, 'command="sensitive" ' + self.public):
            with self.subTest(key=key):
                self.invalid_settings(self.login, key, self.password_hash)

    def test_rejects_unsafe_users_and_unrecognized_hashes(self):
        for login in ('', 'root', '-root', 'admin:owner', 'user name', 'x' * 33, 'user\nsudo: sensitive'):
            with self.subTest(login=login):
                self.invalid_settings(login, self.public, self.password_hash)
        for value in ('', 'sensitive', '$5$salt$' + 'a' * 86, '$6$$' + 'a' * 86,
                      '$6$' + 'a' * 17 + '$' + 'a' * 86, self.password_hash[:-1],
                      self.password_hash + 'b', self.password_hash + '\nruncmd: [sensitive]'):
            with self.subTest(value=value):
                self.invalid_settings(self.login, self.public, value)


class AttendedImagerTests(unittest.TestCase):
    """Test the privileged command boundary with no devices and no subprocesses."""
    def setUp(self):
        import tempfile
        from contextlib import ExitStack, redirect_stdout
        from io import StringIO
        from unittest.mock import Mock

        stack = ExitStack()
        self.addCleanup(stack.close)
        self.out = StringIO()
        stack.enter_context(redirect_stdout(self.out))
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.archive = Mock()
        self.archive.read.return_value = (Path(__file__).resolve().parents[1] / 'config' / spare_imager.MANIFEST).read_bytes()
        self.image = json.loads(self.archive.read.return_value)['os_list'][0]
        temp_factory = tempfile.TemporaryDirectory
        stack.enter_context(patch.object(tempfile, 'TemporaryDirectory',
                          side_effect=lambda **opts: temp_factory(dir=self.root)))
        stack.enter_context(patch.object(Path, 'read_bytes', return_value=b'Raspberry Pi 5 Model B'))
        stack.enter_context(patch.object(spare_imager, '_imager', return_value=['/usr/bin/rpi-imager-cli']))
        self.before = [onboard()]
        self.after = [onboard(), spare()]
        self.devices = stack.enter_context(patch.object(spare_imager, '_devices',
                                           side_effect=[self.before, self.after, self.after, self.after]))
        self.generation = stack.enter_context(patch.object(spare_imager, '_generation', return_value=('100', 8)))
        self.approvals = [SpareImagerTests.login, SpareImagerTests.public, '', 'ERASE sda']
        self.prompt = stack.enter_context(patch('builtins.input', side_effect=self.approvals))
        self.password = 'not-a-real-password-fixture'
        stack.enter_context(patch.object(spare_imager.getpass, 'getpass', return_value=self.password))
        self.signatures = []
        self.fail_write = False
        self.process = stack.enter_context(patch.object(subprocess, 'run', side_effect=self.command))
        self.writes = 0

    def command(self, args, **kw):
        self.assertNotIn(self.password, repr(args))
        self.assertNotIn(SpareImagerTests.password_hash, repr(args))
        self.assertTrue(kw['check'])
        if args[0] == '/usr/bin/openssl':
            self.assertEqual(args[1:], ['passwd', '-6', '-stdin'])
            self.assertEqual(kw['input'], self.password + '\n')
            return subprocess.CompletedProcess(args, 0, SpareImagerTests.password_hash + '\n')
        self.assertEqual(args[0], '/usr/bin/sudo')
        if args[1:] == ['-v']:
            return subprocess.CompletedProcess(args, 0)
        if args[2] == '/usr/sbin/wipefs':
            self.assertEqual(args[1:], ['-n', '/usr/sbin/wipefs', '--no-act', '--json', '--output', 'TYPE', '/dev/sda'])
            return subprocess.CompletedProcess(args, 0, json.dumps({'signatures': self.signatures}), b'')
        self.writes += 1
        self.assertEqual(args[1:7], ['-n', '/usr/bin/rpi-imager-cli', '--quiet', '--sha256',
                                     self.image['extract_sha256'], '--cloudinit-userdata'])
        self.assertEqual(args[8:], [self.image['url'], '/dev/sda'])
        config = Path(args[7])
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        self.assertIn('ssh_pwauth: false', config.read_text())
        self.assertNotIn(self.password, config.read_text())
        self.assertEqual(kw['stderr'], subprocess.DEVNULL)
        self.assertEqual(kw['stdout'], subprocess.DEVNULL)
        if self.fail_write:
            raise subprocess.CalledProcessError(1, args)
        return subprocess.CompletedProcess(args, 0)

    def tearDown(self):
        self.assertFalse(list(self.root.iterdir()))
        self.assertNotIn(self.password, self.out.getvalue())
        self.assertNotIn(SpareImagerTests.password_hash, self.out.getvalue())

    def test_one_explicit_write_with_verification_and_private_settings(self):
        spare_imager.prepare(self.archive)
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.generation.call_count, 3)

    def test_declining_never_asks_for_sudo(self):
        self.prompt.side_effect = [*self.approvals[:-1], 'yes']
        spare_imager.prepare(self.archive)
        self.assertEqual(self.process.call_count, 1)
        self.assertEqual(self.writes, 0)

    def test_foreign_signature_blocks_even_after_approval(self):
        self.signatures = [{'type': 'ext4'}]
        with self.assertRaises(SetupError):
            spare_imager.prepare(self.archive)
        self.assertEqual(self.writes, 0)

    def test_switch_after_sudo_or_final_check_blocks(self):
        self.generation.side_effect = [('10', 8), ('10', 8), ('11', 8)]
        with self.assertRaises(SetupError):
            spare_imager.prepare(self.archive)
        self.assertEqual(self.writes, 0)

    def test_unconfirmed_write_is_not_repeated(self):
        self.fail_write = True
        with self.assertRaisesRegex(SetupError, 'incomplete'):
            spare_imager.prepare(self.archive)
        self.assertEqual(self.writes, 1)
