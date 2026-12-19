"""Disposable private book store and synthetic image archives. No network or real data."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile
import zlib


APP = Path(__file__).resolve().parents[1] / 'modules/anime/app'
with patch.object(sys, 'path', [str(APP), *sys.path]):
    import books


# Solid 4 x 6 images.
JPEG = b64decode('/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYyLjI4LjEwMgD/2wBDAAgEBAQEBAUFBQUFBQYG'
                 'BgYGBgYGBgYGBgYHBwcICAgHBwcGBgcHCAgICAkJCQgICAgJCQoKCgwMCwsODg4RERT/xABLAAEBA'
                 'AAAAAAAAAAAAAAAAAAABwEBAAAAAAAAAAAAAAAAAAAAABABAAAAAAAAAAAAAAAAAAAAABEBAAAAAAAAA'
                 'AAAAAAAAAAAAP/AABEIAAYABAMBIgACEQADEQD/2gAMAwEAAhEDEQA/AL+AD//Z')
WEBP = b64decode('UklGRiQAAABXRUJQVlA4IBgAAAAwAQCdASoEAAYAAgA0JaQAA3AA/vtdAAA=')
LOSSLESS = b64decode('UklGRiIAAABXRUJQVlA4TBYAAAAvA0ABAAfQ/va3v/8BgCD8b5uI6H8I')


def png(width=1, height=1, animate=False):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>II5B', width, height, 8, 0, 0, 0, 0))
            + (chunk(b'acTL', struct.pack('>II', 2, 0)) if animate else b'')
            + chunk(b'IDAT', zlib.compress(bytes(min(65536, (width + 1) * height)))) + chunk(b'IEND', b''))


def cbz(*entries, compression=zipfile.ZIP_DEFLATED, sink=None):
    sink = sink or BytesIO()
    with zipfile.ZipFile(sink, 'w', compression=compression) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return sink.getvalue()


def replace(data, start, fmt, *fields):
    patch = struct.pack(fmt, *fields)
    return data[:start] + patch + data[start + len(patch):]


class BooksTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.store = books.Books(self.path)
        self.disk = SimpleNamespace(total=100 << 30, free=50 << 30)
        disk = patch.object(books.shutil, 'disk_usage', return_value=self.disk)
        disk.start()
        self.addCleanup(disk.stop)
        self.single = cbz(('01.png', png()))

    def add(self, content, title='雪の街　春', mode='rtl'):
        return self.store.import_book(BytesIO(content), len(content), title, mode)

    def test_no_writes_before_import_roundtrip_natural_order_and_original_bytes(self):
        self.assertEqual(self.store.list(), {'books': []})
        with self.assertRaises(books.Problem):
            self.store.download('0' * 32)
        self.assertEqual(list(self.path.iterdir()), [])
        original = cbz(('Vol 2/', b''), ('Vol 2/p10.jpg', JPEG), ('Vol 2/p2.PNG', png(1, 4)),
                       ('Vol 2/p11.webp', WEBP), ('Vol 2/p12.WEBP', LOSSLESS),
                       ('__MACOSX/Vol 2/._p2.PNG', b'finder'), ('ComicInfo.xml', b'<ComicInfo/>'),
                       ('.DS_Store', b'ignore'))
        book = self.add(original)
        other = self.add(self.single, mode='scroll')
        key = book['id']
        self.assertRegex(key, r'^[a-f0-9]{32}$')
        self.assertEqual(set(book), {'id', 'size', 'title', 'mode', 'revision', 'pages', 'page', 'offset'})
        self.assertEqual((book['page'], book['offset'], book['pages']), (1, 0, 4))
        self.assertEqual(self.store.dimensions(key), [[1, 4], [4, 6], [4, 6], [4, 6]])
        self.assertEqual(self.store.page(key, 1), (png(1, 4), 'image/png'))
        self.assertEqual(self.store.page(key, 2), (JPEG, 'image/jpeg'))
        self.assertEqual(self.store.page(key, 3), (WEBP, 'image/webp'))
        self.assertEqual(self.store.page(key, 4), (LOSSLESS, 'image/webp'))
        source, count = self.store.download(key)
        with source:
            self.assertEqual(source.read(), original)
            self.assertEqual(count, len(original))
        changed = self.store.progress(key, book['revision'], 2, 'scroll', 9999)
        self.assertNotEqual(book['revision'], changed['revision'])
        self.assertEqual(changed, dict(book, page=2, offset=9999, mode='scroll', revision=changed['revision']))
        self.assertEqual(books.Books(self.path).list(), {'books': [other, changed]})
        for path in self.path.rglob('*'):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600)
        with self.assertRaises(books.Problem):
            self.store.remove(key, book['revision'])
        self.store.remove(key, changed['revision'])
        self.assertEqual(self.store.list(), {'books': [other]})
        self.assertFalse((self.store.root / key).exists())

    def test_stored_files_and_nonseekable_zip_writers(self):
        class Unseekable(BytesIO):
            def seek(self, *args):
                raise OSError()
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raw = cbz(('page.png', png()), compression=compression, sink=Unseekable())
            self.assertEqual(self.store.page(self.add(raw)['id'], 1)[0], png())

    def test_progress_conflict_and_invalid_arguments(self):
        book = self.add(self.single)
        key, token = book['id'], book['revision']
        for page, mode, offset in ((0, 'rtl', 1), (2, 'ltr', 1), (1, 'RTL', 0), (1, 'rtl', 10000),
                                   (1, 'ltr', -1), (True, 'rtl', 0), (1, 'rtl', False)):
            with self.assertRaises(books.Problem):
                self.store.progress(key, token, page, mode, offset)
        for number in (True, 0, 2, None):
            with self.assertRaises(books.Problem):
                self.store.page(key, number)
        for invalid in (None, '../../../owner.json', '0' * 33):
            with self.assertRaises(books.Problem):
                self.store.download(invalid)
            with self.assertRaises(books.Problem):
                self.store.remove(key, invalid)

        def save(offset):
            try:
                self.store.progress(key, token, 1, 'scroll', offset)
                return True
            except books.Problem:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(save, (100, 250))), [False, True])

    def test_limits_block_before_read_and_short_upload_leaves_no_book(self):
        stream = Mock()
        for length, title in ((0, 'title'), (books.MAX_UPLOAD + 1, 'title'), (True, 'foo'),
                              (100, ' '), (100, 'x' * 141), (100, 'one\nline')):
            with self.assertRaises(books.Problem):
                self.store.import_book(stream, length, title, 'ltr')
        with self.store.upload, self.assertRaises(books.Problem):
            self.store.import_book(stream, 100, 'title', 'ltr')
        self.disk.free = self.disk.total // 5 + 100
        with self.assertRaises(books.Problem):
            self.store.import_book(stream, 100, 'title', 'ltr')
        self.disk.total = 5 << 30
        self.disk.free = 2 << 30
        with self.assertRaises(books.Problem):
            self.store.import_book(stream, 100, 'title', 'ltr')
        stream.read.assert_not_called()
        self.assertFalse(self.store.root.exists())
        self.disk.free = 4 << 30
        with self.assertRaises(books.Problem):
            self.store.import_book(BytesIO(b'PK'), 1024, 'title', 'ltr')
        self.assertEqual(list(self.store.root.iterdir()), [])

    def test_store_limits_and_duplicate_retries(self):
        first = self.add(self.single)
        with self.assertRaisesRegex(books.Problem, 'already'):
            self.add(self.single)
        for key, value in (('MAX_BOOKS', 1), ('MAX_STORAGE', len(self.single) + 1)):
            with patch.object(books, key, value), self.assertRaises(books.Problem):
                self.add(cbz(('02.png', png())))
        self.assertEqual(self.store.list(), {'books': [first]})

    def test_reject_archive_bombs_before_zipfile(self):
        raw = self.single
        end = len(raw) - 22
        for bad in (b'PK', replace(raw, end + 8, '<HH', 1101, 1101),
                    replace(raw, end - 20, '<4s', b'PK\x06\x07'),
                    replace(raw, end + 12, '<I', 2**32 - 1),
                    replace(raw, end + 4, '<H', 1), raw + b'trailing'):
            with patch.object(books.zipfile, 'ZipFile', side_effect=AssertionError), self.assertRaises(books.Problem):
                self.add(bad)
        with patch.object(books, 'MAX_PAGES', 1), self.assertRaises(books.Problem):
            self.add(cbz(('01.png', png()), ('02.png', png())))
        with patch.object(books, 'MAX_EXPANDED', 100), self.assertRaises(books.Problem):
            self.add(cbz(('01.png', png()), ('02.png', png())))
        with patch.object(books, 'MAX_PAGE', 20), self.assertRaises(books.Problem):
            self.add(raw)
        self.assertEqual(list(self.store.root.iterdir()), [])

    def test_dishonest_deflate_size_crc_encryption_and_overlapping_members(self):
        # Normal ZipExtFile truncation would return a valid PNG with a valid CRC.
        raw = cbz(('01.png', png() + bytes(1 << 20)))
        cd = raw.index(b'PK\x01\x02')
        raw = replace(raw, 14, '<I', zlib.crc32(png()))
        raw = replace(raw, 22, '<I', len(png()))
        raw = replace(raw, cd + 16, '<I', zlib.crc32(png()))
        raw = replace(raw, cd + 24, '<I', len(png()))
        two = cbz(('01.png', png()), ('02.png', png()))
        for invalid in (raw, replace(self.single, 14, '<I', 123), replace(self.single, 6, '<H', 1),
                        replace(self.single, self.single.index(b'PK\x01\x02') + 8, '<H', 1),
                        replace(two, two.rindex(b'PK\x01\x02') + 42, '<I', 0)):
            with self.assertRaises(books.Problem):
                self.add(invalid)
        self.assertEqual(list(self.store.root.iterdir()), [])

    def test_paths_collisions_links_and_unsupported_entries(self):
        link = zipfile.ZipInfo('link.png')
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in ('../01.png', 'foo/./01.png', '/a.png', 'foo//01.png', 'C:/a.png',
                     'foo\\01.png', '.hidden/01.png', '01.PNG', '０１.png', '01.png/1.png',
                     'foo.exe', 'nested.zip', 'foo.svg', 'foo\u202e.png', link):
            with self.subTest(name=name), self.assertRaises(books.Problem):
                self.add(cbz(('01.png', png()), (name, png())))
        with self.assertRaises(books.Problem):
            self.add(cbz(('01.png', png()), compression=zipfile.ZIP_BZIP2))
        self.assertEqual(list(self.store.root.iterdir()), [])

    def test_not_an_image_animated_or_oversized(self):
        animated = b'WEBPVP8X' + struct.pack('<I', 10) + b'\x02' + bytes(9) + WEBP[12:]
        for name, data in (('01.png', b'<script>'), ('01.png', png()[:-4]), ('01.png', png(0, 1)),
                           ('01.png', png(1, 16385)), ('01.png', png(6000, 6000)),
                           ('01.png', png(animate=True)), ('01.jpg', png()), ('01.jpg', JPEG[:-2]),
                           ('01.webp', b'RIFF' + struct.pack('<I', len(animated)) + animated)):
            with self.subTest(name=name, length=len(data)), self.assertRaises(books.Problem):
                self.add(cbz((name, data)))
        self.assertEqual(list(self.store.root.iterdir()), [])

    def test_unpublished_or_removed_book_recovers_on_next_import_only(self):
        book = self.add(self.single)
        stage = self.store.root / ('.removed-' + book['id'])
        (self.store.root / book['id']).rename(stage)
        interrupted = self.store.root / ('.incoming-' + 'a' * 32)
        interrupted.mkdir(mode=0o700)
        (interrupted / 'book.cbz').touch(mode=0o600)
        restarted = books.Books(self.path)
        self.assertEqual(restarted.list(), {'books': []})
        self.assertTrue(stage.exists())
        self.assertTrue(interrupted.exists())
        restarted.import_book(BytesIO(self.single), len(self.single), 'Retry', 'ltr')
        self.assertFalse(stage.exists())
        self.assertFalse(interrupted.exists())

    def test_no_overwriting_corrupt_state_or_swapped_files(self):
        book = self.add(self.single)
        key, revision = book['id'], book['revision']
        folder = self.store.root / key
        state, data = folder / 'state.json', folder / 'book.cbz'
        original = state.read_bytes()
        for raw in (b'{', b'{}', b'x' * 16385,
                    json.dumps(dict(json.loads(original), version=2)).encode(),
                    json.dumps(dict(json.loads(original), dimensions=[[0, 1]])).encode()):
            state.write_bytes(raw)
            with self.assertRaises(OSError):
                self.store.progress(key, revision, 1, 'scroll', 0)
            self.assertEqual(state.read_bytes(), raw)
        state.write_bytes(original)
        with patch.object(books.os, 'replace', side_effect=OSError), self.assertRaises(OSError):
            self.store.progress(key, revision, 1, 'scroll', 0)
        self.assertEqual(state.read_bytes(), original)
        data.write_bytes(bytes(len(self.single)))
        with self.assertRaises(OSError):
            self.store.download(key)
        with self.assertRaises(OSError):
            self.store.remove(key, revision)
        self.assertTrue(data.exists())
        data.unlink()
        data.symlink_to(state)
        with self.assertRaises(OSError):
            self.store.list()
        data.unlink()
        os.link(state, data)
        with self.assertRaises(OSError):
            self.store.download(key)
        self.assertEqual(state.read_bytes(), original)

    def test_refuses_insecure_directory_and_foreign_files(self):
        elsewhere = self.path / 'untouched'
        elsewhere.mkdir(mode=0o700)
        self.store.root.symlink_to(elsewhere)
        with self.assertRaises(OSError):
            self.add(self.single)
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.store.root.unlink()
        book = self.add(self.single)
        unexpected = self.store.root / book['id'] / 'keep'
        unexpected.touch(mode=0o600)
        with self.assertRaises(OSError):
            self.store.remove(book['id'], book['revision'])
        self.assertTrue(unexpected.exists())
        self.store.root.chmod(0o755)
        with self.assertRaises(OSError):
            self.store.list()
