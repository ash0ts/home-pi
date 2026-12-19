"""The portable kit only sees disposable Git history, a synthetic Pi and fake approvals."""
from contextlib import ExitStack
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'scripts'))
import pack_phone
import phone_setup
import lib
from lib import first_boot as boot, prior_install as prior


class PhoneSetupTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='phone kit '))).resolve()
        self.home = temp / 'pi user'
        self.home.mkdir(mode=0o700)
        self.target = self.home / 'home-pi'
        self.root = temp / 'checkout'
        self.root.mkdir(mode=0o700)
        self.archive = temp / 'fixture.pyz'
        with zipfile.ZipFile(self.archive, 'w') as kit:
            kit.writestr('revision', 'a' * 40)
            kit.writestr(boot.BUNDLE, 'dummy')

        def mock(module, name, **kwargs):
            return stack.enter_context(patch.object(module, name, **kwargs))

        self.output = io.StringIO()
        for stream in ('stdin', 'stdout', 'stderr'):
            stack.enter_context(patch.object(sys, stream, self.output))
        self.tty = mock(self.output, 'isatty', return_value=True)
        self.argv = [str(self.archive)]
        stack.enter_context(patch.object(sys, 'argv', self.argv))
        stack.enter_context(patch.object(sys, 'platform', 'linux'))
        stack.enter_context(patch.object(pack_phone, 'ROOT', self.root))
        stack.enter_context(patch.dict(os.environ, {'HOME': str(self.home)}))
        self.user = mock(phone_setup.pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=str(self.home)))
        self.platform = mock(boot, 'platform_check')
        self.install = mock(boot, 'remote', side_effect=AssertionError('No package installation'))
        self.markers = mock(prior, 'inspect', return_value={'arm64', 'debian'})
        self.ask = stack.enter_context(patch('builtins.input', side_effect=AssertionError('Unexpected prompt')))
        self.cd = mock(os, 'chdir')
        self.launch = mock(os, 'execv', side_effect=SystemExit(0))

    def test_default_only_inspects_and_dry_runs_do_not_even_inspect(self):
        self.tty.return_value = False
        self.archive.unlink()
        self.markers.return_value = {'settings', 'identity'}
        with patch.object(subprocess, 'run', side_effect=AssertionError):
            for options in ([], ['--setup'], ['--old-card'], ['--prepare-spare']):
                self.assertEqual(phone_setup.main([*options, '--dry-run']), 0)
            self.assertEqual(pack_phone.main(['--dry-run']), 0)
            self.markers.assert_not_called()
            self.user.assert_not_called()
            self.assertEqual(phone_setup.main([]), 0)
            self.markers.assert_called_once()
            self.assertIn('Possible prior setup', self.output.getvalue())
        self.platform.assert_not_called()
        self.install.assert_not_called()
        self.launch.assert_not_called()
        self.assertFalse(list(self.home.iterdir()))
        self.assertFalse(list(self.root.iterdir()))

    def test_setup_requires_private_terminal_owner_and_explicit_mode(self):
        with self.assertRaises(SystemExit) as stopped:
            phone_setup.main(['--old-card', '--setup'])
        self.assertEqual(stopped.exception.code, 2)
        with patch.object(os, 'geteuid', return_value=0):
            self.assertEqual(phone_setup.main(['--setup']), 1)
        self.tty.return_value = False
        self.assertEqual(phone_setup.main(['--setup']), 1)
        self.tty.return_value = True
        self.user.return_value.pw_dir = str(self.root)
        self.assertEqual(phone_setup.main(['--setup']), 1)
        self.platform.assert_not_called()
        self.markers.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_offline_mode_dispatches_only_to_the_card_inspector(self):
        card = Mock()
        card.main.return_value = 1
        with patch.object(lib, 'offline_card', card, create=True), patch.object(subprocess, 'run', side_effect=AssertionError):
            self.assertEqual(phone_setup.main(['--old-card']), 1)
        card.main.assert_called_once_with()
        self.user.assert_not_called()
        self.markers.assert_not_called()
        self.platform.assert_not_called()
        self.launch.assert_not_called()

    def test_damaged_kit_never_reaches_setup_prompts(self):
        self.archive.write_bytes(b'not a kit')
        self.assertEqual(phone_setup.main(['--setup']), 1)
        with zipfile.ZipFile(self.archive, 'w') as kit:
            kit.writestr('revision', 'bad-fixture-value')
        self.assertEqual(phone_setup.main(['--setup']), 1)
        self.assertNotIn('bad-fixture-value', self.output.getvalue())
        self.markers.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_existing_folder_symlink_or_ambiguous_probe_blocks_copy(self):
        with patch.object(boot, 'transfer', side_effect=AssertionError):
            self.target.symlink_to(self.root)
            self.assertEqual(phone_setup.main(['--setup']), 1)
            self.target.unlink()
            self.target.mkdir()
            old = self.target / '.env'
            old.write_text('test-only-private-value')
            self.assertEqual(phone_setup.main(['--setup']), 1)
            self.assertEqual(old.read_text(), 'test-only-private-value')
            self.target.rename(self.home / 'retained')
            for marker in ('alternate', 'docker', 'incomplete', 'mullvad', 'identity'):
                self.markers.return_value = {marker}
                self.assertEqual(phone_setup.main(['--setup']), 1)
            self.markers.side_effect = PermissionError('test-only-private-value')
            self.assertEqual(phone_setup.main(['--setup']), 1)
        self.assertNotIn('test-only-private-value', self.output.getvalue())
        self.assertFalse(self.target.exists())
        self.launch.assert_not_called()

    def test_spare_and_git_approvals_are_separate_and_inventory_is_rechecked(self):
        with patch.object(shutil, 'which', return_value=None), patch.object(boot, 'transfer', side_effect=AssertionError):
            for answer in ('', 'y', 'spare', 'SPARE '):
                self.ask.side_effect = [answer]
                self.assertEqual(phone_setup.main(['--setup']), 0)
            self.ask.side_effect = ['SPARE', 'n']
            self.assertEqual(phone_setup.main(['--setup']), 0)
            self.ask.side_effect = ['SPARE', 'y']
            self.markers.side_effect = [set(), {'identity'}]
            self.assertEqual(phone_setup.main(['--setup']), 1)
            self.install.assert_not_called()
            self.ask.side_effect = ['SPARE', 'y']
            self.markers.side_effect = [set(), set(), {'incomplete'}]
            self.install.side_effect = None
            self.assertEqual(phone_setup.main(['--setup']), 1)
            self.install.assert_called_once_with('git', 'a' * 40)
        self.assertFalse(self.target.exists())

    def build_snapshot(self):
        root = self.root
        (root / 'scripts/lib').mkdir(parents=True)
        for name in pack_phone.SOURCES:
            source = REPO / 'scripts' / name
            target = root / 'scripts' / name
            shutil.copy2(source, target)
        (root / 'config').mkdir()
        manifest = pack_phone.spare_imager.MANIFEST
        shutil.copy2(REPO / 'config' / manifest, root / 'config' / manifest)
        (root / 'pi').write_text('synthetic launcher\n')
        (root / '.gitignore').write_text('.env\nlocal/\n')
        (root / 'local').mkdir(mode=0o700)
        boot.git(root, 'init', '-q', '-b', boot.BRANCH)
        (root / '.git').chmod(0o700)
        boot.git(root, 'add', '.')
        boot.git(root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'Fixture')
        bundle = root / 'local' / boot.BUNDLE
        boot.git(root, 'bundle', 'create', str(bundle), boot.REF)
        bundle.chmod(0o600)
        (root / '.env').write_text('fixture-private-settings')
        (root / 'local/private').write_text('fixture-local-state')
        return bundle, boot.check_checkout(root)

    def test_private_archive_real_git_transfer_and_safe_resume(self):
        bundle, revision = self.build_snapshot()
        self.assertEqual(pack_phone.main([]), 0, self.output.getvalue())
        kit = self.root / 'local/homepi.pyz'
        data = kit.read_bytes()
        self.assertEqual(kit.stat().st_mode & 0o777, 0o600)
        self.assertIn(hashlib.sha256(data).hexdigest(), self.output.getvalue())
        self.assertEqual(pack_phone.main([]), 1)
        self.assertEqual(kit.read_bytes(), data)
        self.assertEqual(pack_phone.package(self.root, bundle), data)
        with zipfile.ZipFile(kit) as archive:
            self.assertCountEqual(archive.namelist(), ['revision', boot.BUNDLE, '__main__.py', 'lib/__init__.py',
                                                      'lib/first_boot.py', 'lib/prior_install.py', 'lib/offline_card.py',
                                                      'lib/spare_imager.py', pack_phone.spare_imager.MANIFEST])
            self.assertEqual(archive.read('revision'), revision.encode())
            self.assertEqual(archive.read(boot.BUNDLE), bundle.read_bytes())
            self.assertEqual(archive.read('__main__.py'), (self.root / 'scripts/phone_setup.py').read_bytes())
        result = subprocess.run([sys.executable, '-I', '-B', str(kit), '--dry-run'], cwd=self.home,
                                check=True, capture_output=True, text=True, timeout=10)
        self.assertIn('--setup', result.stdout)
        self.assertFalse(list(self.home.iterdir()))

        self.argv[0] = str(kit)
        self.ask.side_effect = ['SPARE', 'n']
        self.assertEqual(phone_setup.main(['--setup']), 0, self.output.getvalue())
        self.launch.assert_not_called()
        boot.verify_pi(self.target, revision)
        self.assertFalse((self.target / '.env').exists())
        self.assertFalse((self.target / 'local').exists())
        settings = self.target / '.env'
        settings.write_text('fixture-private-settings')
        self.ask.side_effect = ['y']
        with patch.object(boot, 'transfer', side_effect=AssertionError), self.assertRaises(SystemExit):
            phone_setup.main(['--setup'])
        self.cd.assert_called_once_with(self.target)
        self.launch.assert_called_once_with('./pi', ['./pi', 'guide', '--from-phone'])
        self.assertEqual(settings.read_text(), 'fixture-private-settings')
        self.assertNotIn('fixture-private-settings', self.output.getvalue())

        (self.target / 'pi').write_text('unreviewed edit')
        self.ask.side_effect = AssertionError
        self.assertEqual(phone_setup.main(['--setup']), 1)
        self.launch.assert_called_once()
        self.assertEqual((self.target / 'pi').read_text(), 'unreviewed edit')
        (self.root / 'scripts/phone_setup.py').write_text('unreviewed edit')
        with self.assertRaises(boot.SetupError):
            pack_phone.package(self.root, bundle)
