"""Pin and stage the read-only code and configuration mounted by Media and Anime."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

from lib.config import ConfigError, ROOT, atomic_write, reject_root

# Only these files enter a container. Never copy a working tree, ignored files,
# a local settings file, or a Python bytecode cache into a release.
FILES = {
    'media': ('disabled', 'nginx.conf', 'resolv.conf'),
    'anime': ('app/app.css', 'app/app.js', 'app/books.py', 'app/bridge.py', 'app/bridge_client.py',
              'app/chapters.py', 'app/chat.js', 'app/chat.py', 'app/film_feed.py', 'app/index.html',
              'app/ipc.py', 'app/library.py', 'app/matching.py', 'app/nginx.conf',
              'app/personal.css', 'app/personal.js', 'app/personal.py', 'app/queue_client.py',
              'app/reader.css', 'app/reader.js', 'app/reader.py', 'app/travel.js',
              'app/screen_match.py', 'app/server.py', 'app/shelf.js', 'app/shelf.py',
              'app/show_feed.py', 'app/sources.py', 'app/suggestions.py'),
}
RESOLVER = ('media', 'resolv.conf')
MOUNTS = {
    'media-gateway': {'/etc/nginx/nginx.conf': ('media', 'nginx.conf'), '/etc/resolv.conf': RESOLVER},
    'torrserver': {'/etc/resolv.conf': RESOLVER, '/usr/bin/ffmpeg': ('media', 'disabled'),
                   '/usr/bin/ffprobe': ('media', 'disabled')},
    'anime': {'/app': ('anime', 'app')},
    'anime-bridge': {'/app': ('anime', 'app'), '/etc/resolv.conf': RESOLVER},
    'anime-gateway': {'/app': ('anime', 'app')},
}


def _read_files(base, names, *, staged=False):
    files = {}
    for relative in names:
        path = base / relative
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024 or path.parent.is_symlink()
                or (staged and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600
                                or info.st_nlink != 1))):
            raise ConfigError('Release inputs must be regular files. Inspect links, size, ownership and permissions.')
        files[relative] = path.read_bytes()
    return files


def _digest(files):
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def _candidate(root, name):
    source = root / 'modules' / name
    if source.is_symlink() or source.parent.is_symlink():
        raise ConfigError('Release modules must be regular directories.')
    files = _read_files(source, FILES[name])
    return root / 'local/releases' / name / _digest(files), files


def validate_model(root, services):
    """Resolve only requested releases, using no private state for static validation."""
    releases = {}
    for service in MOUNTS.keys() & services.keys():
        mounts = {row['target']: row for row in services[service].get('volumes', [])}
        if '/app' in MOUNTS[service] and any(target.startswith('/app/') for target in mounts):
            raise ConfigError('Nested mounts cannot override the reviewed Anime files.')
        for target, (name, relative) in MOUNTS[service].items():
            if name not in releases:
                releases[name] = _candidate(root, name)
            path, _ = releases[name]
            mount = mounts.get(target, {})
            if (mount.get('source') != str(path / relative) or mount.get('type') != 'bind'
                    or mount.get('read_only') is not True or mount.get('bind', {}).get('create_host_path') is not False):
                raise ConfigError('Release pins or read-only mounts differ from the reviewed files. Review changes and refresh pins with python3 -B scripts/releases.py --write.')
    return releases


def _directory(path, *, create=False, private=True):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022
            or (private and stat.S_IMODE(info.st_mode) != 0o700)):
        raise ConfigError('Unsafe release directory. Inspect links, ownership and permissions. Existing files were preserved.')


def _verify_snapshot(path, name):
    # A retained release may have been built with a different file list.
    # Verify its own digest independently of the checkout awaiting approval.
    _directory(path)
    directory = path
    if name == 'anime':
        directory = path / 'app'
        _directory(directory)
        if set(path.iterdir()) != {directory}:
            raise ConfigError('Unexpected files in the staged release.')
    names = [str(p.relative_to(path)) for p in directory.iterdir()]
    if not 1 <= len(names) <= 64 or _digest(_read_files(path, names, staged=True)) != path.name:
        raise ConfigError('A staged release differs from its content hash. Preserve it for inspection before recovering.')


def stage(root, services):
    """Called under command_lock only on first activation or after verified backup."""
    for name, (path, files) in validate_model(root, services).items():
        _directory(root / 'local', create=True, private=False)
        _directory(root / 'local/releases', create=True)
        _directory(path.parent, create=True)
        if not path.exists() and not path.is_symlink():
            # Publish the complete tree at once. Never patch or repoint a mounted
            # path, even when reverting to a previously staged version.
            with tempfile.TemporaryDirectory(dir=path.parent) as temp:
                directory = Path(temp)
                for relative, data in files.items():
                    (directory / relative).parent.mkdir(mode=0o700, exist_ok=True)
                    atomic_write(directory / relative, data)
                directory.rename(path)
        _verify_snapshot(path, name)


def verify_mounts(root, service, mounts, spec=None):
    """Verify actual read-only sources before writer restarts, even on candidate HEAD."""
    installed = {}
    if service not in MOUNTS:
        return installed
    if not isinstance(mounts, list) or not all(isinstance(row, dict) for row in mounts):
        raise ConfigError('Unable to verify the installed runtime mounts.')
    if '/app' in MOUNTS[service] and any(str(row.get('Destination')).startswith('/app/') for row in mounts):
        raise ConfigError('Nested mounts cannot override the reviewed Anime files.')
    for target, (name, relative) in MOUNTS[service].items():
        actual = [row for row in mounts if row.get('Destination') == target]
        base = root / 'local/releases' / name
        source = Path(str(actual[0].get('Source', ''))) if actual else Path()
        if (len(actual) != 1 or actual[0].get('Type') != 'bind' or actual[0].get('RW') is not False
                or source.parent.parent != base or source.name != relative
                or not re.fullmatch('[a-f0-9]{64}', source.parent.name)):
            raise ConfigError('Unsafe or legacy runtime mount. Follow docs/release-snapshots.md before restart or update.')
        if name in installed and installed[name] != source.parent.name:
            raise ConfigError('A container mixes different releases. Inspect its read-only mounts.')
        if name not in installed:
            _directory(root / 'local', private=False)
            _directory(base.parent)
            _directory(base)
            _verify_snapshot(source.parent, name)
            installed[name] = source.parent.name
    if spec is not None:
        require_matching(root, {service: spec}, [{'service': service, 'releases': installed}])
    return installed


def require_matching(root, services, records):
    """An unchanged interpreter image is insufficient for recreation or re-enabling."""
    for record in records:
        name = record['service']
        if name in MOUNTS:
            releases = validate_model(root, {name: services[name]})
            if record.get('releases') != {key: path.name for key, (path, _) in releases.items()}:
                raise ConfigError('Installed runtime files differ from the Compose pins. Return to the deployed revision or use ./pi update with a verified backup.')


def refresh_pins(root):
    """Maintainers review and commit literal bind paths alongside changed code."""
    digests = {name: _candidate(root, name)[0].name for name in FILES}
    for name in FILES:
        path = root / 'modules' / name / 'compose.yaml'
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ConfigError('A Compose fragment must be a regular file.')
        original = path.read_text()
        updated = re.sub(r'(?<=\./local/releases/)(anime|media)/[a-f0-9]{64}(?=/)',
                         lambda match: match[1] + '/' + digests[match[1]], original)
        if updated != original:
            atomic_write(path, updated, stat.S_IMODE(path.stat().st_mode))


def verify_legacy(root, service, details):
    """The one-time migration may archive only stopped, checkout-bound predecessors."""
    expected = {
        'media-vpn': {},
        'media-gateway': {'/etc/nginx/nginx.conf': 'media/nginx.conf', '/etc/resolv.conf': 'media/resolv.conf'},
        'torrserver': {'/etc/resolv.conf': 'media/resolv.conf'},
        'anime': {'/app': 'anime/app', '/etc/resolv.conf': 'media/resolv.conf'},
    }
    if details['running'] or service not in expected:
        raise ConfigError('The legacy migration requires the original stopped Media and Anime containers.')
    for target, relative in expected[service].items():
        matches = [row for row in details['mounts'] if row.get('Destination') == target]
        if (len(matches) != 1 or matches[0].get('Type') != 'bind' or matches[0].get('RW') is not False
                or matches[0].get('Source') != str(root / 'modules' / relative)):
            raise ConfigError('Legacy runtime files differ from the original mounts. Inspect the installation before migration.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Refresh tracked release pins only. No runtime files or containers change.')
    parser.add_argument('--write', required=True, action='store_true')
    parser.parse_args()
    try:
        reject_root()
        refresh_pins(ROOT)
    except (ConfigError, OSError):
        sys.exit('Unable to refresh pins. Check out regular source files and run as the checkout owner.')
