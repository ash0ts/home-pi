"""Mac bootstrap tests use disposable Git snapshots and never contact a host."""
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'scripts'))
import mac_setup
from lib import first_boot as boot


class LauncherTests(unittest.TestCase):
    def test_dry_run_from_another_directory_without_private_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'checkout with spaces'
            (root / 'scripts/lib').mkdir(parents=True)
            for item in ('Set up Home Pi.command', 'scripts/mac_setup.py', 'scripts/lib/first_boot.py'):
                shutil.copy2(REPO / item, root / item)
            before = set(root.rglob('*'))
            result = subprocess.run([str(root / 'Set up Home Pi.command'), '--dry-run'], cwd=td,
                                    text=True, capture_output=True, check=True)
            self.assertIn('./pi guide --from-mac', result.stdout)
            self.assertEqual(set(root.rglob('*')), before)
        with patch('builtins.input', side_effect=AssertionError), patch.object(subprocess, 'run', side_effect=AssertionError), \
                patch.object(mac_setup, 'local_build', side_effect=AssertionError), redirect_stdout(io.StringIO()):
            self.assertEqual(mac_setup.main(['--dry-run']), 0)

    def test_only_interactive_non_root_private_ipv4_targets(self):
        for name, address in (('root', '10.1.1.5'), ('-l', '10.1.1.5'), ('u@x', '10.1.1.5'),
                              ('test', '10.1.1.1;whoami'), ('test', '192.0.2.10'), ('a', '127.0.0.1'),
                              ('a', '169.254.0.1'), ('a', '10.1.1.1\n'), ('a', '10.01.0.1')):
            with self.subTest(name=name, address=address), self.assertRaises(boot.SetupError):
                mac_setup.destination(name, address)
        self.assertEqual(mac_setup.destination('pi-test', '172.16.5.39'), 'pi-test@172.16.5.39')
        with patch('builtins.input', side_effect=AssertionError), redirect_stderr(io.StringIO()):
            with patch.object(os, 'geteuid', return_value=0):
                self.assertEqual(mac_setup.main([]), 1)
            with patch.object(sys.stdin, 'isatty', return_value=False):
                self.assertEqual(mac_setup.main([]), 1)

    def test_negative_answers_or_unexpected_probe_prevent_next_stage(self):
        for decisions, observed, expected in [
                ([''], None, []), (['y', 'n'], b'git', ['check']), (['y', ''], b'copy', ['check']),
                (['y', ''], b'ready', ['check']), (['y'], b'unknown', ['check'])]:
            with patch('builtins.input', side_effect=decisions), patch.object(mac_setup, 'session', return_value=observed) as run, \
                    patch.object(mac_setup, 'local_build', return_value=('a'*40, b'fixture')), redirect_stdout(io.StringIO()):
                if observed == b'unknown':
                    with self.assertRaises(boot.SetupError):
                        mac_setup.launch('fixture')
                else:
                    mac_setup.launch('fixture')
                self.assertEqual([c.args[2] for c in run.call_args_list], expected)

    def test_missing_git_is_a_separate_confirmed_stage(self):
        with patch.object(mac_setup, 'session', side_effect=[b'git', None, b'copy', None, None]) as run, \
                patch.object(mac_setup, 'local_build', return_value=('a'*40, b'fixture')), \
                patch.object(mac_setup, 'confirm', return_value=True) as approve, redirect_stdout(io.StringIO()):
            mac_setup.launch('fixture')
        self.assertEqual([c.args[2] for c in run.call_args_list], ['check', 'git', 'check', 'copy', 'guide'])
        self.assertEqual(approve.call_count, 4)

    def test_platform_and_disk_checks_stop_before_transfer(self):
        home = Mock()
        home.stat.return_value.st_uid = 1000
        with patch.object(os, 'geteuid', return_value=1000), patch.object(boot.platform, 'system', return_value='Linux'), \
                patch.object(boot.platform, 'machine', return_value='aarch64') as machine, \
                patch.object(Path, 'is_file', return_value=True), patch.object(Path, 'is_char_device', return_value=True) as tun, \
                patch.object(shutil, 'disk_usage', return_value=Mock(total=32 * 1024**3, free=17 * 1024**3)) as usage:
            boot.platform_check(home)
            usage.return_value.free = 5 * 1024**3
            with self.assertRaisesRegex(boot.SetupError, '20%'):
                boot.platform_check(home)
            tun.return_value = False
            with self.assertRaisesRegex(boot.SetupError, '/dev/net/tun'):
                boot.platform_check(home)
            tun.return_value = True
            machine.return_value = 'armv7l'
            with self.assertRaisesRegex(boot.SetupError, '64-bit'):
                boot.platform_check(home)

    def test_session_never_forwards_extra_ports_or_agent(self):
        for action in ('check', 'copy', 'git', 'guide'):
            with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'ready')) as run:
                mac_setup.session('fixture', 'a'*40, action, first=action == 'check')
            argv = run.call_args.args[0]
            self.assertEqual(argv[0], 'ssh')
            self.assertIn('ForwardAgent=no', argv)
            self.assertIn('StrictHostKeyChecking=' + ('ask' if action == 'check' else 'yes'), argv)
            self.assertIn('-tt' if action in ('git', 'guide') else '-T', argv)
            self.assertEqual(argv[-2], 'fixture')
            args = shlex.split(argv[-1])
            self.assertEqual(args[:4], ['python3', '-I', '-B', '-c'])
            self.assertEqual(args[4], Path(boot.__file__).read_text())
            self.assertEqual(args[-2:], [action, 'a'*40])
            forwards = [argv[i+1] for i,v in enumerate(argv) if v == '-L']
            self.assertEqual(forwards, ['127.0.0.1:13001:127.0.0.1:3001', '127.0.0.1:18081:127.0.0.1:8081']
                             if action == 'guide' else [])
            if forwards:
                self.assertIn('ExitOnForwardFailure=yes', argv)
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 255, b'PRIVATE')):
            with self.assertRaises(boot.SetupError) as stopped:
                mac_setup.session('fixture', 'a'*40, 'check', first=True)
        self.assertNotIn('PRIVATE', str(stopped.exception))


class BundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        snapshot = tempfile.TemporaryDirectory(prefix='fixture ')
        cls.addClassCleanup(snapshot.cleanup)
        cls.snapshot = Path(snapshot.name).resolve()
        (cls.snapshot / 'local').mkdir(mode=0o700)
        boot.git(cls.snapshot, 'init', '--quiet', '-b', boot.BRANCH)
        (cls.snapshot / '.git').chmod(0o700)
        (cls.snapshot / 'pi').write_text('test fixture\n')
        (cls.snapshot / '.gitignore').write_text('local/\n.env\n')
        boot.git(cls.snapshot, 'add', '.')
        cls.commit(cls.snapshot, 'First')
        boot.git(cls.snapshot, 'bundle', 'create', 'local/' + boot.BUNDLE, boot.REF)
        (cls.snapshot / 'local' / boot.BUNDLE).chmod(0o600)
        cls.revision = boot.check_checkout(cls.snapshot)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='home pi temporary ')
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / 'checkout with spaces'
        shutil.copytree(self.snapshot, self.root)
        self.dest = self.home / 'home-pi'
        self.path = self.root / 'local' / boot.BUNDLE
        self.data = self.path.read_bytes()

    @staticmethod
    def commit(root, name):
        boot.git(root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qam', name)

    def copy(self, revision=None, data=None):
        mask = os.umask(0o077)
        try:
            boot.transfer(self.home, self.dest, revision or self.revision, io.BytesIO(data or self.data))
        finally:
            os.umask(mask)

    def test_launch_and_resume_git_round_trip(self):
        def simulate(target, rev, action, data=None, first=False):
            self.assertEqual(rev, self.revision)
            output = io.StringIO()
            with patch.object(Path, 'home', return_value=self.home), patch.object(boot, 'platform_check'), \
                    patch.object(sys, 'stdin', Mock(buffer=io.BytesIO(data or b''))), redirect_stdout(output):
                if action == 'guide':
                    with patch.object(os, 'chdir') as cd, patch.object(os, 'execv', side_effect=SystemExit) as run, \
                            self.assertRaises(SystemExit):
                        boot.remote(action, rev)
                    cd.assert_called_once_with(self.dest)
                    run.assert_called_once_with('./pi', ['./pi', 'guide', '--from-mac'])
                else:
                    boot.remote(action, rev)
            return output.getvalue().strip().encode()
        with patch.object(mac_setup, 'ROOT', self.root), patch.object(mac_setup, 'session', side_effect=simulate) as run, \
                patch.object(mac_setup, 'confirm', return_value=True), redirect_stdout(io.StringIO()):
            mac_setup.launch('fixture')
            self.assertEqual((self.dest / '.git' / boot.BUNDLE).stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.dest.stat().st_mode & 0o777, 0o700)
            self.assertEqual((self.dest / 'pi').stat().st_mode & 0o777, 0o644)
            self.assertEqual((self.dest / 'pi').read_text(), 'test fixture\n')
            (self.dest / '.env').write_text('private example\n')
            mac_setup.launch('fixture')
            self.assertEqual((self.dest / '.env').read_text(), 'private example\n')
            self.assertEqual([c.args[2] for c in run.call_args_list], ['check', 'copy', 'guide', 'check', 'guide'])

    def test_wrong_revision_truncated_bundle_and_existing_directory(self):
        for case in [dict(revision='0'*40), dict(data=self.data[:40])]:
            with self.assertRaises(boot.SetupError):
                self.copy(**case)
            self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        with self.assertRaises(FileExistsError):
            self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_dirty_changed_or_linked_local_build_stops_before_ssh(self):
        with patch.object(mac_setup, 'ROOT', self.root), patch.object(mac_setup, 'session', side_effect=AssertionError):
            (self.root / 'pi').write_text('pending changes\n')
            with self.assertRaises(boot.SetupError):
                mac_setup.launch('fixture')
            self.commit(self.root, 'Second')
            with self.assertRaises(boot.SetupError):
                mac_setup.launch('fixture')
            self.path.unlink()
            self.path.symlink_to(self.root / 'pi')
            with self.assertRaises(boot.SetupError):
                mac_setup.launch('fixture')

    def test_no_foreign_or_modified_resume(self):
        self.copy()
        boot.git(self.dest, 'remote', 'set-url', 'origin', 'https://example.invalid/repo')
        with self.assertRaises(boot.SetupError):
            boot.verify_pi(self.dest, self.revision)
        boot.git(self.dest, 'remote', 'set-url', 'origin', str(self.dest / '.git' / boot.BUNDLE))
        (self.dest / 'pi').write_text('pending change\n')
        with self.assertRaises(boot.SetupError):
            boot.verify_pi(self.dest, self.revision)
        with self.assertRaises(boot.SetupError):
            boot.check_checkout(self.dest, '0'*40)
        link = self.home / 'link'
        link.symlink_to(self.root)
        with self.assertRaises(boot.SetupError):
            boot.verify_pi(link, self.revision)


if __name__ == '__main__':
    unittest.main()
