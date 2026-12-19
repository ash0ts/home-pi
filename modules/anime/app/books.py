"""Owner-supplied comics. Read one bounded image at a time, never extract a ZIP."""
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import struct
import threading
import unicodedata
import zipfile
import zlib

from library import Problem, _commit
from personal import _text, _unique


MIB = 1024 * 1024
MAX_UPLOAD = 96 * MIB
MAX_PAGE = 8 * MIB
MAX_PAGES = 512
MAX_EXPANDED = 256 * MIB
MAX_BOOKS = 100
MAX_STORAGE = 2048 * MIB
MODES = ('rtl', 'ltr', 'scroll')
FORMATS = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'webp': 'image/webp'}
INVALID = 'Choose a single unencrypted CBZ or ZIP of still JPEG, PNG or WebP pages.'
STALE = 'This book changed on another device. Refresh and reopen it before editing.'
MISSING = 'Book not found. Refresh your reading list.'


def _bounded(value, limit, low=1):
    return type(value) is int and low <= value <= limit


def _dimensions(width, height):
    if not (_bounded(width, 16384) and _bounded(height, 16384) and width * height <= 30000000):
        raise Problem('Resize pages to at most 16,384 pixels per side and 30 megapixels each.')
    return [width, height]


def _chunks(data, start, png):
    """Walk PNG or RIFF chunk boundaries without processing ancillary payloads."""
    for _ in range(4096):
        if start == len(data):
            return
        if png:
            size, kind = struct.unpack_from('>I4s', data, start)
            end = start + size + 12
        else:
            kind, size = struct.unpack_from('<4sI', data, start)
            end = start + size + 8 + (size & 1)
        if end > len(data):
            raise ValueError()
        if png and zlib.crc32(memoryview(data)[start + 4:end - 4]) != struct.unpack_from('>I', data, end - 4)[0]:
            raise ValueError()
        yield kind, memoryview(data)[start + 8:start + 8 + size]
        start = end
    raise ValueError()


def _image(data, mime):
    """Check container, still-image type and dimensions. The browser decodes pixels."""
    if mime == 'image/png' and data.startswith(b'\x89PNG\r\n\x1a\n'):
        dimensions, pixels, ended = None, False, False
        for kind, chunk in _chunks(data, 8, True):
            if ended or kind in (b'acTL', b'fcTL', b'fdAT'):
                raise ValueError()
            if dimensions is None:
                if kind != b'IHDR' or len(chunk) != 13:
                    raise ValueError()
                dimensions = _dimensions(*struct.unpack_from('>II', chunk))
            elif kind == b'IHDR':
                raise ValueError()
            pixels |= kind == b'IDAT' and len(chunk) > 0
            ended = kind == b'IEND' and not chunk
        if ended and pixels:
            return dimensions
    if mime == 'image/jpeg' and data.startswith(b'\xff\xd8') and data.endswith(b'\xff\xd9'):
        cursor, dimensions = 2, None
        for _ in range(1024):
            prefix, marker, size = struct.unpack_from('>BBH', data, cursor)
            if prefix != 255 or size < 2 or cursor + 2 + size > len(data) - 2:
                raise ValueError()
            if marker in (0xc0, 0xc1, 0xc2) and size >= 8:
                if dimensions:
                    raise ValueError()
                height, width = struct.unpack_from('>HH', data, cursor + 5)
                dimensions = _dimensions(width, height)
            elif marker == 0xda:  # Start of scan
                if dimensions and size >= 6:
                    return dimensions
                raise ValueError()
            elif marker not in (0xc4, 0xdb, 0xdd, 0xfe) and not 0xe0 <= marker <= 0xef:
                raise ValueError()
            cursor += 2 + size
    if (mime == 'image/webp' and data.startswith(b'RIFF') and data[8:12] == b'WEBP'
            and int.from_bytes(data[4:8], 'little') == len(data) - 8):
        frame, canvas = None, None
        for kind, chunk in _chunks(data, 12, False):
            if kind in (b'ANIM', b'ANMF') or (frame and kind in (b'VP8 ', b'VP8L', b'VP8X')):
                raise ValueError()
            if kind == b'VP8X':
                if canvas or len(chunk) != 10 or chunk[0] & 2:
                    raise ValueError()
                canvas = _dimensions(1 + int.from_bytes(chunk[4:7], 'little'),
                                     1 + int.from_bytes(chunk[7:10], 'little'))
            elif kind == b'VP8 ':
                if chunk[3:6] != b'\x9d\x01\x2a':
                    raise ValueError()
                w, h = struct.unpack_from('<HH', chunk, 6)
                frame = _dimensions(w & 16383, h & 16383)
            elif kind == b'VP8L':
                if chunk[:1] != b'\x2f':
                    raise ValueError()
                bits, = struct.unpack_from('<I', chunk, 1)
                if bits >> 29:
                    raise ValueError()
                frame = _dimensions(1 + (bits & 16383), 1 + ((bits >> 14) & 16383))
        if frame and (canvas is None or canvas == frame):
            return frame
    raise ValueError()


def _directory(source, size):
    # ZipFile would allocate the directory and all its ZipInfo objects before
    # infolist(). Limit both bytes and count first, and reject ZIP64 overrides.
    source.seek(max(0, size - 65577))
    tail = source.read(65577)
    end = tail.rfind(b'PK\x05\x06')
    if end < 20 or tail[end - 20:end - 16] == b'PK\x06\x07':
        raise ValueError()
    disk, start, entries, total, length, offset, comment = struct.unpack_from('<4H2IH', tail, end + 4)
    if (disk or start or entries != total or not 1 <= total <= 1100 or length > 256 * 1024
            or end + 22 + comment != len(tail) or offset + length + 22 + comment != size):
        raise ValueError()
    with zipfile.ZipFile(source) as archive:
        members = sorted(archive.infolist(), key=lambda item: item.header_offset)
    if (len(members) != total or members[0].header_offset != 0
            or sum(item.file_size for item in members) > MAX_EXPANDED):
        raise Problem('Split the book into smaller ZIPs of at most 256 MiB uncompressed.')
    return members, offset


def _names(members):
    files, folders, seen = set(), set(), set()
    pages = []
    for item in members:
        name = unicodedata.normalize('NFKC', item.orig_filename).casefold()
        path = name.removesuffix('/') if item.is_dir() else name
        parts = path.split('/')
        kind = stat.S_IFMT(item.external_attr >> 16)
        if (not path or len(path) > 512 or not path.isprintable() or '\\' in path or ':' in path
                or len(parts) > 16 or any(not p or p.endswith(('.', ' ')) for p in parts)
                or kind not in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)
                or item.flag_bits & ~0x80e or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or item.volume or item.filename != item.orig_filename or name in seen or path in files or (not item.is_dir() and path in folders)):
            raise ValueError()
        seen.add(name)
        parents = {'/'.join(parts[:n]) for n in range(1, len(parts))}
        if files.intersection(parents):
            raise ValueError()
        folders.update(parents)
        if item.is_dir():
            if item.file_size:
                raise ValueError()
            folders.add(path)
            continue
        files.add(path)
        if not 0 < item.file_size <= MAX_PAGE or item.compress_size > MAX_PAGE + 65536:
            raise Problem('Each page must be nonempty and at most 8 MiB.')
        # Common scanner / Finder sidecars are checked but never parsed or served.
        if (parts[-1] in ('comicinfo.xml', '.ds_store', 'thumbs.db') or parts[-1].startswith('._')):
            if item.file_size > MIB:
                raise ValueError()
            continue
        stem, _, extension = parts[-1].rpartition('.')
        mime = FORMATS.get(extension)
        if not stem or not mime or any(p.startswith('.') for p in parts):
            raise ValueError()
        order = tuple(int(p) if i % 2 else p for i, p in enumerate(re.split(r'(\d+)', path)))
        pages.append((order, path, item, mime))
    if not 1 <= len(pages) <= MAX_PAGES:
        raise Problem('Choose a book with 1 to 512 image pages.')
    return sorted(pages)


def _inflate(source, item, end):
    # Also check local headers and the *actual* inflated length. ZipExtFile
    # otherwise truncates output at the advertised size, hiding dishonest sizes.
    source.seek(item.header_offset)
    signature, _, flags, method, _, _, crc, packed, size, names, extra = struct.unpack(
        '<4s5H3I2H', source.read(30))
    name = source.read(names).decode('utf-8' if flags & 0x800 else 'cp437')
    if (signature != b'PK\x03\x04' or name != item.orig_filename or flags != item.flag_bits
            or method != item.compress_type):
        raise ValueError()
    source.seek(extra, os.SEEK_CUR)
    gap = end - source.tell() - item.compress_size
    if (gap not in ((12, 16) if flags & 8 else (0,)) or item.compress_size > MAX_PAGE + 65536):
        raise ValueError()
    raw = source.read(item.compress_size)
    if gap:
        if gap == 16 and source.read(4) != b'PK\x07\x08':
            raise ValueError()
        crc, packed, size = struct.unpack('<3I', source.read(12))
    if (crc, packed, size) != (item.CRC, item.compress_size, item.file_size):
        raise ValueError()
    if method == zipfile.ZIP_DEFLATED:
        decoder = zlib.decompressobj(-15)
        raw = decoder.decompress(raw, size + 1)
        if not decoder.eof or decoder.unused_data:
            raise ValueError()
    if len(raw) != size or zlib.crc32(raw) != crc:
        raise ValueError()
    return raw


def _inspect(source, size, number=None):
    try:
        members, offset = _directory(source, size)
        pages = _names(members)
        ends = {member: members[i + 1].header_offset if i + 1 < len(members) else offset
                for i, member in enumerate(members)}
        if number is not None:
            _, _, member, mime = pages[number - 1]
            data = _inflate(source, member, ends[member])
            return data, mime, _image(data, mime)
        dimensions = [_image(_inflate(source, member, ends.pop(member)), mime)
                      for _, _, member, mime in pages]
        for member, end in ends.items():  # Verify even ignored members.
            _inflate(source, member, end)
        return dimensions
    except (zipfile.BadZipFile, struct.error, ValueError, NotImplementedError, IndexError, zlib.error):
        raise Problem(INVALID) from None


def _key(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{32}', value) is not None


def _place(page, pages, mode, offset):
    return _bounded(page, pages) and mode in MODES and _bounded(offset, 9999, 0)


def _private_dir(path):
    meta = path.lstat()
    if (not stat.S_ISDIR(meta.st_mode) or stat.S_IMODE(meta.st_mode) != 0o700
            or meta.st_uid != os.getuid()):
        raise OSError()


def _private_file(meta, limit):
    if (not stat.S_ISREG(meta.st_mode) or stat.S_IMODE(meta.st_mode) != 0o600
            or meta.st_uid != os.getuid() or meta.st_nlink != 1 or meta.st_size > limit):
        raise OSError()
    return meta.st_size


def _open(path, limit):
    def opener(name, flags):
        return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)

    source = open(path, 'rb', opener=opener)
    try:
        _private_file(os.fstat(source.fileno()), limit)
    except OSError:
        source.close()
        raise
    return source


def _sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _original(folder, state):
    # Only return or discard the exact bytes that passed import. Page reads
    # check just the bounded member to avoid scanning a whole book per turn.
    source = _open(folder / 'book.cbz', MAX_UPLOAD)
    try:
        digest = hashlib.sha256()
        for block in iter(lambda: source.read(65536), b''):
            digest.update(block)
        if digest.hexdigest() != state['digest']:
            raise OSError()
        source.seek(0)
        return source
    except OSError:
        source.close()
        raise


def _clean(stage):
    # Only our unpublished, private transaction directories are disposable.
    _private_dir(stage)
    entries = list(stage.iterdir())
    for path in entries:
        if path.name not in ('book.cbz', 'state.json'):
            raise OSError()
        _private_file(path.lstat(), MAX_UPLOAD)
    for path in entries:
        path.unlink()
    stage.rmdir()


def _validate(state, key, size):
    book = state['book']
    if (state.keys() != {'version', 'book', 'dimensions', 'digest', 'order'}
            or not _bounded(state['version'], 1) or not _bounded(state['order'], 2**63 - 1)
            or not isinstance(state['digest'], str) or not re.fullmatch('[0-9a-f]{64}', state['digest'])
            or book.keys() != {'id', 'title', 'page', 'pages', 'size', 'mode', 'offset', 'revision'}
            or book['id'] != key or not _key(book['revision']) or not book['title']
            or _text(book, 'title', 140) != book['title']
            or not _bounded(book['size'], MAX_UPLOAD) or book['size'] != size
            or not _bounded(book['pages'], MAX_PAGES)
            or not _place(book['page'], book['pages'], book['mode'], book['offset'])
            or not isinstance(state['dimensions'], list) or len(state['dimensions']) != book['pages']
            or any(not isinstance(d, list) or len(d) != 2 or _dimensions(*d) != d for d in state['dimensions'])):
        raise ValueError()


class Books:
    """One writer process. Publish a book and its reading position in one rename."""
    def __init__(self, directory):
        self.root = directory / 'books'
        self.lock = threading.Lock()
        self.upload = threading.Lock()

    def _read(self, key, revision=None):
        if not _key(key):
            raise Problem(MISSING)
        folder = self.root / key
        try:
            _private_dir(self.root)
            _private_dir(folder)
        except FileNotFoundError:
            raise Problem(MISSING) from None
        size = _private_file((folder / 'book.cbz').lstat(), MAX_UPLOAD)
        with _open(folder / 'state.json', 16384) as source:
            raw = source.read(16385)
        try:
            state = json.loads(raw.decode(), object_pairs_hook=_unique)
            _validate(state, key, size)
        except (ValueError, KeyError, AttributeError, TypeError, RecursionError, Problem):
            raise OSError() from None  # Preserve unknown formats and corrupt data.
        if revision is not None and state['book']['revision'] != revision:
            raise Problem(STALE)
        return state

    def _all(self, recover=False):
        try:
            _private_dir(self.root)
        except FileNotFoundError:
            return []
        records = []
        for folder in self.root.iterdir():
            if re.fullmatch(r'\.(incoming|removed)-[0-9a-f]{32}', folder.name):
                if recover:
                    _clean(folder)
                continue
            if not _key(folder.name) or len(records) >= MAX_BOOKS:
                raise OSError()
            records.append(self._read(folder.name))
        return sorted(records, key=lambda r: r['order'], reverse=True)

    def list(self):
        with self.lock:
            return {'books': [r['book'] for r in self._all()]}

    def dimensions(self, key):
        with self.lock:
            return self._read(key)['dimensions']

    def progress(self, key, revision, page, mode, offset):
        with self.lock:
            if not _key(revision):
                raise Problem(STALE)
            state = self._read(key, revision)
            book = state['book']
            if not _place(page, book['pages'], mode, offset):
                raise Problem('Check the page and reading direction.')
            book.update(page=page, mode=mode, offset=offset, revision=secrets.token_hex(16))
            _commit(self.root / key / 'state.json', state)
            return book

    def remove(self, key, revision):
        with self.lock:
            if not _key(revision):
                raise Problem(STALE)
            state = self._read(key, revision)
            folder = self.root / key
            stage = self.root / ('.removed-' + key)
            if os.path.lexists(stage) or {p.name for p in folder.iterdir()} != {'book.cbz', 'state.json'}:
                raise OSError()
            _original(folder, state).close()
            folder.rename(stage)
            _sync(self.root)
            _clean(stage)

    def download(self, key):
        with self.lock:
            state = self._read(key)
            return _original(self.root / key, state), state['book']['size']

    def page(self, key, number):
        with self.lock:
            state = self._read(key)
            if not _bounded(number, state['book']['pages']):
                raise Problem('Choose a page in this book.')
            with _open(self.root / key / 'book.cbz', MAX_UPLOAD) as source:
                data, mime, dimensions = _inspect(source, state['book']['size'], number)
            if dimensions != state['dimensions'][number - 1]:
                raise OSError()
            return data, mime

    def import_book(self, stream, length, title, mode):
        if not _bounded(length, MAX_UPLOAD):
            raise Problem('Choose a CBZ or ZIP up to 96 MiB.')
        try:
            title = _text({'title': title}, 'title', 140)
        except ValueError:
            title = ''
        if not title or mode not in MODES:
            raise Problem('Enter a title of up to 140 characters and choose a reading direction.')
        if not self.upload.acquire(blocking=False):
            raise Problem('Another upload is in progress. Try again when it finishes.')
        try:
            with self.lock:
                records = self._all(recover=True)
                if len(records) >= MAX_BOOKS or sum(r['book']['size'] for r in records) + length > MAX_STORAGE:
                    raise Problem('Books can hold 100 imports or 2 GiB. Remove a book to make room.')
                disk = shutil.disk_usage(self.root.parent)
                if disk.free - length - MIB < max(2048 * MIB, disk.total // 5):
                    raise Problem('Free space on the Pi first. Leave at least 20% and 2 GiB available.')
                if not self.root.exists():
                    self.root.mkdir(mode=0o700)
                    _sync(self.root.parent)
            # Keep ordinary reads and progress saves available while the phone sends data.
            return self._stage(stream, length, title, mode, records)
        finally:
            self.upload.release()

    def _stage(self, stream, length, title, mode, records):
        key = secrets.token_hex(16)
        stage = self.root / ('.incoming-' + key)
        stage.mkdir(mode=0o700)
        try:
            digest = hashlib.sha256()
            remaining = length
            fd = os.open(stage / 'book.cbz', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
            with os.fdopen(fd, 'w+b') as archive:
                while remaining:
                    data = stream.read(min(remaining, 65536))
                    if not data or len(data) > remaining:
                        raise Problem('The upload was interrupted. Choose the file again.')
                    remaining -= len(data)
                    archive.write(data)
                    digest.update(data)
                if any(r['digest'] == digest.hexdigest() for r in records):
                    raise Problem('This file is already in Books. Refresh to open it.')
                archive.flush()
                dimensions = _inspect(archive, length)
                os.fsync(archive.fileno())
            book = dict(id=key, title=title, page=1, pages=len(dimensions), size=length,
                        mode=mode, offset=0, revision=secrets.token_hex(16))
            state = dict(version=1, book=book, digest=digest.hexdigest(), dimensions=dimensions,
                         order=records[0]['order'] + 1 if records else 1)
            # Nothing inside this directory is visible until publication.
            fd = os.open(stage / 'state.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, 'wb') as out:
                out.write(json.dumps(state).encode())
                out.flush()
                os.fsync(out.fileno())
            _sync(stage)
            with self.lock:
                target = self.root / key
                if os.path.lexists(target):
                    raise OSError()
                stage.rename(target)
                _sync(self.root)
            return book
        finally:
            if os.path.lexists(stage):
                _clean(stage)
