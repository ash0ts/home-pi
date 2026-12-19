"""Private model preparation with miniature, in-memory HTTPS responses."""
from contextlib import ExitStack
import hashlib
import io
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from lib import chat_model as model
from lib.config import ConfigError


DATA = b'GGUF-model-fixture'
REDIRECT = 'https://' + model._CDN + model._OBJECT + '?signed=fixture-only'
GIB = 1024**3


class Response(io.BytesIO):
    def __init__(self, data=DATA, status=200, **headers):
        super().__init__(data)
        self.status = status
        self.getheader = headers.get

    def read1(self, size):
        if not 0 < size <= 1024**2:
            raise AssertionError('Expected a bounded read')
        return super().read1(min(size, 4))


class ChatModelTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.directory = self.root / 'local/chat-model'
        self.file = self.directory / 'model.gguf'
        stack.enter_context(patch.object(model, '_BYTES', len(DATA)))
        stack.enter_context(patch.object(model, '_SHA256', hashlib.sha256(DATA).hexdigest()))
        self.https = stack.enter_context(patch.object(model.http.client, 'HTTPSConnection'))
        self.connection = self.https.return_value
        self.connection.getresponse.return_value = Response()
        self.memory = stack.enter_context(patch.object(Path, 'read_text', return_value='MemAvailable:  1572864 kB\n'))
        self.disk = stack.enter_context(patch.object(os, 'fstatvfs', return_value=SimpleNamespace(
            f_blocks=20 * GIB, f_bavail=4 * GIB + len(DATA), f_frsize=1)))

    def retained(self):
        self.directory.mkdir(mode=0o700, parents=True)
        self.file.write_bytes(DATA)
        self.file.chmod(0o600)

    def test_direct_https_only_verified_bytes_then_offline_reuse(self):
        self.connection.getresponse.side_effect = [
            Response(status=302, Location=REDIRECT),
            Response(**{'Content-Length': str(len(DATA))})]
        with patch.dict(os.environ, {'HTTPS_PROXY': 'http://example.invalid', 'HF_TOKEN': 'fixture-only'}):
            model.prepare(self.root)
        self.assertEqual(self.https.call_args_list,
                         [call('huggingface.co', timeout=30), call('us.aws.cdn.hf.co', timeout=30)])
        self.assertEqual(self.connection.request.call_args_list,
                         [call('GET', urlsplit(model._SOURCE).path), call('GET', model._OBJECT + '?signed=fixture-only')])
        self.assertEqual(list(self.directory.iterdir()), [self.file])
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertEqual(self.file.stat().st_nlink, 1)
        self.assertEqual(self.file.read_bytes(), DATA)
        before = self.file.stat()
        model.prepare(self.root)
        model.verify(self.root)
        self.assertTrue(os.path.samestat(before, self.file.stat()))
        self.assertEqual(before.st_mtime_ns, self.file.stat().st_mtime_ns)
        self.assertEqual(self.https.call_count, 2)

    def test_preview_missing_verify_and_root_never_write(self):
        model.prepare(self.root, dry_run=True)
        with self.assertRaises(ConfigError):
            model.verify(self.root)
        with patch.object(os, 'geteuid', return_value=0), self.assertRaises(ConfigError):
            model.prepare(self.root)
        self.assertEqual(list(self.root.iterdir()), [])
        self.disk.assert_not_called()
        self.memory.assert_not_called()
        self.https.assert_not_called()

    def test_running_mounts_refuse_extra_data_overlays_and_writable_models(self):
        weights = dict(Type='bind', Source=str(self.file), Destination='/models/model.gguf', RW=False)
        socket = dict(Type='bind', Source=str(self.root / 'local/anime-web/chat'), Destination='/run/chat', RW=True)
        model.verify_mounts(self.root, [weights, socket, dict(Type='tmpfs', Destination='/tmp')])
        for mounts in ([socket], [weights, socket, socket], [dict(weights, RW=True), socket],
                       [weights, dict(socket, Source=str(self.root / 'anime/data'))],
                       [weights, socket, dict(socket, Destination='/tmp')]):
            with self.assertRaises(ConfigError):
                model.verify_mounts(self.root, mounts)

    def test_resource_reserve_is_after_download_and_uses_available_ram(self):
        for total, free in ((20, 4), (8, 2)):
            with self.subTest(total=total), self.assertRaisesRegex(ConfigError, 'filesystem'):
                self.disk.return_value = SimpleNamespace(f_blocks=total * GIB, f_bavail=free * GIB, f_frsize=1)
                model.prepare(self.root)
        self.disk.return_value.f_bavail += len(DATA)
        for memory in ('MemFree:  3000000 kB', 'MemAvailable:  1572863 kB', 'MemAvailable:  1572864 B'):
            self.memory.return_value = memory
            with self.subTest(memory=memory), self.assertRaisesRegex(ConfigError, 'available RAM'):
                model.prepare(self.root)
        self.https.assert_not_called()
        self.assertFalse(self.file.exists())

    def test_bad_or_interrupted_response_never_publishes(self):
        for response in (Response(DATA[:-1]), Response(DATA + b'x'), Response(b'X' * len(DATA)),
                         Response(status=206), Response(**{'Content-Length': '1'}),
                         Response(**{'Content-Encoding': 'gzip'}), TimeoutError(REDIRECT)):
            self.connection.getresponse.side_effect = [response]
            with self.subTest(response=type(response)), self.assertRaises(ConfigError) as failure:
                model.prepare(self.root)
            self.assertNotIn('signed=', str(failure.exception))
            self.assertEqual(list(self.directory.iterdir()), [])
        with patch.object(model.time, 'monotonic', side_effect=[0, 1801]), self.assertRaises(ConfigError):
            self.connection.getresponse.side_effect = [Response()]
            model.prepare(self.root)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_reject_untrusted_or_repeated_redirects(self):
        for target in (REDIRECT.replace('https:', 'http:'), REDIRECT.replace('.co/', '.co.example.invalid/'),
                       REDIRECT.replace('https://', 'https://username@'), REDIRECT.replace('.co/', '.co:8443/'),
                       REDIRECT.replace('/xet-', '/other-'), REDIRECT + '#fragment', '/relative'):
            self.https.reset_mock()
            self.connection.getresponse.side_effect = [Response(status=302, Location=target)]
            with self.subTest(target=target), self.assertRaises(ConfigError):
                model.prepare(self.root)
            self.https.assert_called_once_with('huggingface.co', timeout=30)
        self.connection.getresponse.side_effect = [Response(status=302, Location=REDIRECT) for _ in range(2)]
        with self.assertRaises(ConfigError):
            model.prepare(self.root)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_unsafe_or_changed_existing_file_never_replaced(self):
        self.retained()
        for damage in ('digest', 'size', 'mode', 'hard link', 'symlink', 'fifo'):
            self.file.unlink()
            self.file.write_bytes(DATA)
            self.file.chmod(0o600)
            if damage == 'digest':
                self.file.write_bytes(b'X' * len(DATA))
            elif damage == 'size':
                self.file.write_bytes(DATA[:-1])
            elif damage == 'mode':
                self.file.chmod(0o644)
            elif damage == 'hard link':
                os.link(self.file, self.root / 'retained')
            elif damage == 'symlink':
                self.file.unlink()
                self.file.symlink_to(self.root / 'retained')
            else:
                self.file.unlink()
                os.mkfifo(self.file, mode=0o600)
            before = self.file.lstat()
            for operation in (model.prepare, model.verify):
                with self.subTest(damage=damage, op=operation.__name__), self.assertRaises(ConfigError):
                    operation(self.root)
                after = self.file.lstat()
                self.assertTrue(os.path.samestat(before, after))
                self.assertEqual((before.st_mode, before.st_mtime_ns), (after.st_mode, after.st_mtime_ns))
        self.https.assert_not_called()

    def test_foreign_owner_fails_offline_before_any_change(self):
        self.retained()
        real_fstat = os.fstat

        def foreign_model(fd):
            info = real_fstat(fd)
            if stat.S_ISREG(info.st_mode):
                return SimpleNamespace(st_mode=info.st_mode, st_nlink=1, st_uid=info.st_uid + 1)
            return info

        with patch.object(os, 'fstat', side_effect=foreign_model):
            for operation in (model.verify, model.prepare):
                with self.assertRaisesRegex(ConfigError, 'ownership'):
                    operation(self.root)
        self.assertEqual(self.file.read_bytes(), DATA)
        self.https.assert_not_called()

    def test_unsafe_directory_path_rejected(self):
        self.retained()
        for directory in (self.directory, self.root / 'local', self.root):
            with self.subTest(directory=directory.name):
                original = stat.S_IMODE(directory.stat().st_mode)
                directory.chmod(0o755 if directory == self.directory else 0o777)
                with self.assertRaises(ConfigError):
                    model.prepare(self.root)
                directory.chmod(original)
                moved = directory.with_name(directory.name + '-private')
                directory.rename(moved)
                try:
                    directory.symlink_to(moved)
                    for operation in (model.prepare, model.verify):
                        with self.assertRaises(ConfigError):
                            operation(self.root)
                finally:
                    directory.unlink()
                    moved.rename(directory)
        self.https.assert_not_called()

    def test_competing_file_at_publication_wins(self):
        def concurrent_creation():
            self.file.write_bytes(b'other')
            return Response()

        self.connection.getresponse.side_effect = concurrent_creation
        with self.assertRaises(ConfigError):
            model.prepare(self.root)
        self.assertEqual(list(self.directory.iterdir()), [self.file])
        self.assertEqual(self.file.read_bytes(), b'other')
