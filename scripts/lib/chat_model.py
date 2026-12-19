"""Prepare the reviewed Qwen model once. Activation only verifies a local file."""
from contextlib import ExitStack, closing
import fcntl
import hashlib
import http.client
import os
from pathlib import Path
import re
import secrets
import stat
import time
from urllib.parse import urlsplit

from lib.config import ConfigError, reject_root


# Qwen/Qwen2.5-0.5B-Instruct-GGUF (Apache-2.0), one immutable Q4_K_M file.
_SOURCE = ('https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/'
           '9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf')
_CDN = 'us.aws.cdn.hf.co'
_OBJECT = ('/xet-bridge-us/66e98ad5d89bf05ecbbdfe9e/'
           '0663b826e09042345d6e2069d9655cd3ae84812d8f39a5894bed7b24fc0e86cc')
_BYTES = 491400032
_SHA256 = '74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db'
_FILE = 'model.gguf'
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_MISSING = 'Chat model missing. Review modules/chat/README.md and run ./pi prepare-chat --download.'


def _capacity(directory, needed):
    disk = os.fstatvfs(directory)
    if disk.f_bavail * disk.f_frsize - needed < max(2 * 1024**3, disk.f_blocks * disk.f_frsize / 5):
        raise ConfigError('Leave at least 2 GiB and 20% of the filesystem free after preparing Chat.')
    memory = Path('/proc/meminfo').read_text(encoding='ascii')
    available = re.search(r'^MemAvailable:\s+([0-9]+) kB$', memory, re.MULTILINE)
    if not available or int(available[1]) < 1536 * 1024:
        raise ConfigError('Chat setup needs at least 1.5 GiB of available RAM. Leave Chat disabled for now.')


def _check_bytes(source, output=None):
    digest = hashlib.sha256()
    remaining = _BYTES
    deadline = time.monotonic() + 1800
    while chunk := source.read1(min(1024 * 1024, remaining + 1)):
        if time.monotonic() > deadline:
            raise ConfigError('Chat model transfer timed out. Check the connection before retrying.')
        remaining -= len(chunk)
        if remaining < 0:
            raise ConfigError('Chat model is larger than the reviewed file.')
        digest.update(chunk)
        if output is not None:
            output.write(chunk)
    if remaining or digest.hexdigest() != _SHA256:
        raise ConfigError('Chat model size or SHA-256 differs from the reviewed file. Inspect it before retrying.')


def _download(output):
    # Direct HTTPS does not inherit proxy settings, cookies, auth or redirect handlers.
    # Only the signed query can vary. Never log it or expose errors containing it.
    url = urlsplit(_SOURCE)
    for hop in range(2):
        with closing(http.client.HTTPSConnection(url.netloc, timeout=30)) as connection:
            connection.request('GET', url.path + ('?' + url.query if url.query else ''))
            with connection.getresponse() as response:
                if not hop and response.status in (301, 302, 303, 307, 308):
                    url = urlsplit(response.getheader('Location', ''))
                    if ((url.scheme, url.netloc, url.path) != ('https', _CDN, _OBJECT)
                            or url.fragment or not url.query):
                        raise ConfigError('Chat model download redirected outside the reviewed source.')
                    continue
                if (response.status != 200 or response.getheader('Content-Encoding', 'identity') != 'identity'
                        or response.getheader('Content-Length') not in (None, str(_BYTES))):
                    raise ConfigError('The reviewed Chat model is unavailable or its download changed.')
                _check_bytes(response, output)
                return


def _install(directory):
    temporary = '.model-' + secrets.token_hex(16)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, 'wb') as output:
            os.fchmod(fd, 0o600)
            _download(output)
            output.flush()
            os.fsync(fd)
        # A competing file, even a broken symlink, must win over our download.
        os.link(temporary, _FILE, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
    finally:
        os.unlink(temporary, dir_fd=directory)
    os.fsync(directory)


def _model(root, *, install):
    with ExitStack() as stack:
        directory = None
        for part in (root, 'local', 'chat-model'):
            try:
                child = os.open(part, _DIR, dir_fd=directory)
            except FileNotFoundError:
                if not install or directory is None:
                    raise ConfigError(_MISSING) from None
                os.mkdir(part, 0o700, dir_fd=directory)
                child = os.open(part, _DIR, dir_fd=directory)
            stack.callback(os.close, child)
            info = os.fstat(child)
            if (info.st_uid != os.geteuid() or info.st_mode & 0o022
                    or (part == 'chat-model' and stat.S_IMODE(info.st_mode) != 0o700)):
                raise ConfigError('Check ownership and permissions of the checkout, local and private Chat directory.')
            directory = child

        if install:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            fd = os.open(_FILE, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        except FileNotFoundError:
            if not install:
                raise ConfigError(_MISSING) from None
            _capacity(directory, _BYTES)
            _install(directory)
            return
        with os.fdopen(fd, 'rb') as existing:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size != _BYTES):
                raise ConfigError('Preserve the existing Chat model. Check size, ownership, links and mode 0600.')
            _check_bytes(existing)
            if not os.path.samestat(info, os.stat(_FILE, dir_fd=directory, follow_symlinks=False)):
                raise ConfigError('The Chat model changed during verification. Inspect the existing file.')
        if install:
            _capacity(directory, 0)


def verify(root: Path):
    """Verify a retained model without writing, locking or accessing the network."""
    try:
        _model(root, install=False)
    except OSError:
        raise ConfigError('Cannot safely read local/chat-model/model.gguf. Check file type, links and access.') from None


def verify_mounts(root: Path, mounts):
    """Check the actual read-only model and restrict all writable host access."""
    expected = {'/models/model.gguf': (root / 'local/chat-model/model.gguf', False),
                '/run/chat': (root / 'local/anime-web/chat', True)}
    for mount in mounts:
        target = mount.get('Destination')
        if target == '/tmp' and mount.get('Type') == 'tmpfs':
            continue
        path, writable = expected.pop(target, (None, None))
        if (path is None or mount.get('Type') != 'bind' or mount.get('RW') is not writable
                or mount.get('Source') != str(path) or path.resolve() != path):
            raise ConfigError('Unexpected Chat container mount. Check the model and private socket paths.')
    if expected:
        raise ConfigError('A required Chat container mount is missing.')


def prepare(root: Path, *, dry_run=False):
    """Explicit owner action. Never repair or replace an existing model."""
    if dry_run:
        return
    reject_root()
    try:
        _model(root, install=True)
    except (OSError, ValueError, http.client.HTTPException):
        raise ConfigError('Chat model setup failed. Check private paths, available resources and direct HTTPS access.') from None
