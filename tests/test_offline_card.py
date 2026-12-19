"""Offline-card workflow with fake devices, command output and sudo. No device access."""
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from lib import offline_card as card


def disk(name, major, booted=False):
    def row(suffix, minor, size, fstype, mount):
        return {'name': name + suffix, 'type': 'part' if suffix else 'disk', 'size': size,
                'tran': None if suffix else 'usb', 'rm': True, 'fstype': fstype, 'mountpoints': [mount],
                'uuid': 'private-uuid-' + suffix if suffix else None, 'maj:min': f'{major}:{minor}'}
    return dict(row('', 0, 256_000_000_000, None, None), children=[
        row('1', 1, 512_000_000, 'vfat', '/boot/firmware' if booted else None),
        row('2', 2, 255_000_000_000, 'ext4', '/' if booted else None)])


class OfflineCardTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)

        def fake(obj, attr, **options):
            return stack.enter_context(patch.object(obj, attr, **options))

        self.console = io.StringIO()
        for name in ('stdin', 'stdout', 'stderr'):
            fake(sys, name, new=self.console)
        self.tty = fake(self.console, 'isatty', return_value=True)
        fake(sys, 'platform', new='linux')
        self.uid = fake(os, 'geteuid', return_value=1000)
        fake(os, 'uname', return_value=SimpleNamespace(machine='aarch64'))
        self.spare, self.old = disk('sda', 9, True), disk('sdb', 8)
        self.after = [self.spare, self.old]
        self.steps = ['READY', 'old_user', '', 'CHECK']
        self.input = stack.enter_context(patch('builtins.input', side_effect=self.steps))
        self.model, self.sequence = b'Raspberry Pi 5 Model B', b'123'
        self.open = stack.enter_context(patch('builtins.open', side_effect=self.reader))
        self.device = fake(os, 'lstat', side_effect=self.device_stat)
        self.validation = fake(subprocess, 'run')
        fake(subprocess, 'Popen', side_effect=AssertionError('external command in fixture'))
        self.output = fake(card, '_output', side_effect=self.respond)
        self.snapshots = 0
        self.requests = []
        self.checkout = '/home/old_user/home-pi'
        self.folders = {'/etc', '/home', '/home/old_user', self.checkout,
                        self.checkout + '/tailscale', self.checkout + '/tailscale/var-lib'}
        self.files = {'/etc/debian_version', '/etc/rpi-issue', self.checkout + '/docker-compose.yml',
                      self.checkout + '/.env', self.checkout + '/tailscale/var-lib/tailscaled.state'}
        self.banner = b'debugfs 1.47.2 (1-Jan-2025)\n'

    def reader(self, name, mode):
        self.assertEqual(mode, 'rb')
        return io.BytesIO({'/sys/firmware/devicetree/base/model': self.model,
                           '/sys/block/sdb/diskseq': self.sequence}[name])

    def device_stat(self, name):
        index = ['/dev/sdb', '/dev/sdb1', '/dev/sdb2'].index(name)
        return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=os.makedev(8, index))

    def respond(self, argv, limit):
        if argv[0] == '/usr/bin/lsblk':
            self.assertEqual(argv[1:], ['--json', '--bytes', '--tree', '--output', card._COLUMNS])
            self.snapshots += 1
            rows = [self.spare] if self.snapshots == 1 else self.after
            return json.dumps({'blockdevices': rows}).encode()
        self.assertTrue(self.validation.called)
        self.assertEqual(argv[:6], ['/usr/bin/sudo', '-n', '--', '/usr/sbin/debugfs', '-c', '-R'])
        self.assertEqual(argv[7:], ['/dev/sdb2'])
        self.assertRegex(argv[6], r'^stat /[A-Za-z0-9._/-]+$')
        path = argv[6][5:]
        self.assertNotIn('..', path)
        self.requests.append(path)
        if path not in self.folders | self.files:
            return self.banner + path.encode() + b': File not found by ext2_lookup \n'
        kind = b'directory' if path in self.folders else b'regular'
        return self.banner + b'Inode: 43   Type: ' + kind + b'    Mode:  0600   Flags: 0x0\nprivate-xattr'

    def test_only_metadata_on_the_new_card_and_revalidate_before_each_read_and_after(self):
        self.assertEqual(card.main(), 0, self.console.getvalue())
        self.validation.assert_called_once_with(['/usr/bin/sudo', '-v'], cwd='/', env=card._ENV,
                                                check=True, timeout=90)
        self.assertEqual(self.snapshots, len(self.requests) + 4)
        self.assertIn(self.checkout + '/.env', self.requests)
        report = self.console.getvalue()
        self.assertIn('Tailscale state file', report)
        self.assertIn('No login', report)
        for sensitive in ('old_user', 'private-uuid', 'private-xattr', 'Inode:', 'File not found'):
            self.assertNotIn(sensitive, report)

    def test_no_automatic_probe_or_privilege_when_cancelled(self):
        self.input.side_effect = ['']
        self.assertEqual(card.main(), 0)
        self.output.assert_not_called()
        self.input.side_effect = [*self.steps[:3], 'no']
        self.assertEqual(card.main(), 0)
        self.validation.assert_not_called()
        self.assertFalse(self.requests)

    def test_reject_root_redirected_terminal_wrong_platform_and_untrusted_names(self):
        self.uid.return_value = 0
        self.assertEqual(card.main(), 1)
        self.uid.return_value = 1000
        self.tty.return_value = False
        self.assertEqual(card.main(), 1)
        self.tty.return_value = True
        self.model = b'unknown'
        self.assertEqual(card.main(), 1)
        self.model = b'Raspberry Pi 5'
        for name in ('root', 'u\nwrite', 'person name', '-option', '../etc', 'a;sudo', 'a' * 33):
            self.input.side_effect = ['READY', name]
            self.assertEqual(card.main(), 1)
        self.output.assert_not_called()
        self.validation.assert_not_called()

    def test_wrong_disk_shape_mounted_ambiguous_or_changed_root(self):
        for index, changed in (
            (None, {'name': 'mmcblk0'}), (None, {'size': 512_000_000_000}),
            (None, {'type': 'loop'}), (None, {'rm': False}), (None, {'tran': 'sata'}),
            (None, {'mountpoints': ['/']}), (None, {'children': []}),
            (0, {'fstype': 'ext4'}), (0, {'mountpoints': ['/media/private']}), (0, {'size': 9_000_000_000}),
            (1, {'name': '../../sdb2'}), (1, {'fstype': 'crypto_LUKS'}),
            (1, {'children': [{}]}), (1, {'mountpoints': [None, '/']}), (1, {'maj:min': '8:55'}), (1, {'size': 0}),
        ):
            candidate = disk('sdb', 8)
            (candidate if index is None else candidate['children'][index]).update(changed)
            with self.subTest(changed=changed), self.assertRaises(card.Stop):
                card._identify({'sda': self.spare}, {'sda': self.spare, candidate['name']: candidate})
        for rows in ({}, {'sda': self.spare}, {'sdb': self.old},
                     {'sda': self.spare, 'sdb': self.old, 'sdc': disk('sdc', 7)},
                     {'sda': self.old, 'sdb': self.old}):
            with self.assertRaises(card.Stop):
                card._identify({'sda': self.spare}, rows)
        self.validation.assert_not_called()

    def test_device_swap_while_awaiting_sudo_stops_before_first_read(self):
        self.validation.side_effect = lambda *a, **kw: setattr(self, 'sequence', b'124')
        self.assertEqual(card.main(), 1)
        self.assertFalse(self.requests)

    def test_final_recheck_detects_mount_and_withholds_report(self):
        def reply(args, limit):
            result = self.respond(args, limit)
            if self.requests and self.requests[-1] == '/srv':
                self.old['children'][1]['mountpoints'] = ['/media/private']
            return result
        self.output.side_effect = reply
        self.assertEqual(card.main(), 1)
        self.assertIn('mounted', self.console.getvalue())
        self.assertNotIn('Tailscale state file', self.console.getvalue())

    def test_debugfs_unexpected_type_or_diagnostic_does_not_leak(self):
        self.output.side_effect = None
        for raw in (b'', b'private', self.banner + b'Inode: 543   Type: symlink    Mode:  0777\nprivate',
                    self.banner + b'private: File not found by ext2_lookup'):
            self.output.return_value = raw
            with self.assertRaises(card.Stop) as error:
                card._metadata('/dev/sdb2', '/etc', True)
            self.assertNotIn('private', str(error.exception))


class BoundedOutputTests(unittest.TestCase):
    def test_oversize_and_idle_subprocesses_are_stopped_without_display(self):
        for payload, readable in ((b'private text', True), (b'', False)):
            with patch.object(subprocess, 'Popen') as run, patch.object(card.select, 'select',
                    return_value=([True] if readable else [], [], [])), patch.object(os, 'read', return_value=payload):
                child = MagicMock()
                child.poll.return_value = None
                run.return_value.__enter__.return_value = child
                with self.assertRaises(card.Stop) as exc:
                    card._output(['fixture'], 3)
                self.assertNotIn('private', str(exc.exception))
                child.kill.assert_called_once()
                self.assertEqual(run.call_args.kwargs['stderr'], subprocess.STDOUT)
                self.assertEqual(run.call_args.kwargs['stdin'], subprocess.DEVNULL)
