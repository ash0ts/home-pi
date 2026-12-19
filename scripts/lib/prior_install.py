"""Read-only preflight, also sent as standalone Python to an owner-confirmed Pi.

Only stat fixed names. Never load files from the installation, run its code,
list a directory, or assume that an absent marker means storage is empty.
"""
from contextlib import ExitStack
import json
import os
import pwd
import stat
import sys


SYSTEM = {
    'arm64': '64-bit ARM kernel',
    'debian': 'Debian version file',
    'pi_os': 'Raspberry Pi OS image marker',
    'boot': 'Pi boot configuration',
}
EVIDENCE = {
    'default': 'Home Pi folder in your home directory',
    'alternate': 'Another possible Home Pi folder',
    'compose': 'Compose definition',
    'settings': 'Private settings file (.env)',
    'records': 'Selection, deployment, enrollment or backup records',
    'tailscale': 'Project Tailscale data directory',
    'identity': 'Tailscale state file',
    'pihole': 'Pi-hole configuration directory',
    'kuma': 'Uptime Kuma data directory',
    'database': 'Uptime Kuma database',
    'speedtest': 'Speedtest data directory. Keep the original encryption key.',
    'webtop': 'Webtop configuration directory',
    'apps': 'Homer, Home Assistant, Syncthing or FreshRSS data directory',
    'media': 'Media or Library data directory',
    'vpn': 'Private WireGuard configuration file',
    'host_ts': 'Host Tailscale data directory',
    'mullvad': 'Host Mullvad installation or settings',
    'docker': 'Container storage directory. Its project is unknown.',
    'incomplete': 'Check incomplete. A location was inaccessible, linked or unexpected.',
}

# The original installer used ~/home-pi or the working Compose directory.
# Check the home directory itself only for specific app or Compose markers.
COMPOSE = ('docker-compose.yaml', 'docker-compose.yml', 'compose.yaml', 'compose.yml')
DIRECTORIES = {
    'pihole': ('pihole/etc-pihole', 'pihole/etc-dnsmasq.d'),
    'tailscale': ('tailscale/var-lib',),
    'kuma': ('uptime-kuma/data',),
    'speedtest': ('speedtest-tracker/config',),
    'webtop': ('webtop/config',),
    'apps': ('homer/assets', 'home-assistant/config', 'syncthing', 'freshrss'),
    'media': ('torrserver/config', 'anime/data'),
}
FILES = {
    'settings': ('.env',),
    'records': ('local/selection.json', 'local/current-deployment.json', 'local/access-enrollment.json',
                'local/routes-owned.json', 'local/last-backup.json', 'local/last-full-backup.json'),
    'identity': ('tailscale/var-lib/tailscaled.state',),
    'database': ('uptime-kuma/data/kuma.db',),
    'vpn': ('local/media-wireguard.key', 'local/wireguard-private-key'),
}

_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _check(root, relative, directory):
    # Keep every parent pinned while looking up its child. O_NOFOLLOW on
    # just the leaf would still follow a replaced checkout or bind parent.
    with ExitStack() as stack:
        *parents, name = relative.split('/')
        for component in parents:
            root = os.open(component, _DIR, dir_fd=root)
            stack.callback(os.close, root)
        info = os.stat(name, dir_fd=root, follow_symlinks=False)
        expected = stat.S_ISDIR if directory else stat.S_ISREG
        if not expected(info.st_mode) or (not directory and info.st_nlink != 1):
            raise OSError('Unexpected marker type')
        return info


def inspect(root, home):
    """Return fixed markers only. root and home are injectable for isolated fixtures."""
    if not home.startswith('/') or any(part in ('', '.', '..') for part in home[1:].split('/')):
        raise ValueError('Unexpected home directory')
    home = home[1:]
    found = set()
    projects = set()

    def seen(key, *paths, directory=False):
        matched = False
        for path in paths:
            try:
                entry = _check(fd, path, directory)
                if key in ('default', 'alternate'):
                    # Case variants can name the same folder on some filesystems.
                    identity = entry.st_dev, entry.st_ino
                    if identity in projects:
                        continue
                    projects.add(identity)
                found.add(key)
                matched = True
            except FileNotFoundError:
                continue
            except OSError:
                found.add('incomplete')
        return matched

    fd = os.open(root, _DIR)
    try:
        if os.uname().machine in ('arm64', 'aarch64'):
            found.add('arm64')
        seen('debian', 'etc/debian_version')
        seen('pi_os', 'etc/rpi-issue')
        if not seen('boot', 'boot/firmware/config.txt'):
            seen('boot', 'boot/config.txt')
        seen('docker', 'var/lib/docker', 'var/lib/containerd', directory=True)
        seen('host_ts', 'var/lib/tailscale', directory=True)
        seen('mullvad', 'etc/mullvad-vpn', 'var/cache/mullvad-vpn', directory=True)
        seen('mullvad', 'etc/apt/sources.list.d/mullvad.list')
        seen('pihole', 'etc/pihole', directory=True)

        try:
            if _check(fd, home, True).st_uid != os.geteuid():
                raise OSError('Unexpected home owner')
        except OSError:
            return found | {'incomplete'}
        locations = [home + '/' + suffix for suffix in ('home-pi', 'HomePi', 'homepi', 'Home-Pi',
                                                        'docker/home-pi', 'Documents/GitHub/home-pi')]
        for base in [home, *locations, 'opt/home-pi', 'srv/home-pi']:
            if base != home and not seen('default' if base == locations[0] else 'alternate', base, directory=True):
                continue
            project = seen('compose', *(base + '/' + p for p in COMPOSE))
            for key, paths in DIRECTORIES.items():
                if seen(key, *(base + '/' + p for p in paths), directory=True):
                    project = True
            if project or base != home:
                for key, paths in FILES.items():
                    seen(key, *(base + '/' + p for p in paths))
    finally:
        os.close(fd)
    return found


def _encode(markers):
    return json.dumps({'schema_version': 1, 'markers': sorted(markers)}, separators=(',', ':')).encode('ascii')


def _decode(raw):
    # Reject banners, unknown or duplicate fields and terminal control bytes.
    try:
        if not isinstance(raw, bytes) or len(raw) > 4096:
            raise ValueError
        values = json.loads(raw)['markers']
        if isinstance(values, list) and set(values) <= SYSTEM.keys() | EVIDENCE.keys():
            if raw.strip() == _encode(set(values)):
                return set(values)
    except (ValueError, KeyError, TypeError, RecursionError):
        pass
    raise ValueError('Unrecognized Pi inspection reply. Preserve the card and check the SSH connection.')


def has_evidence(raw_bytes):
    return bool(_decode(raw_bytes) & EVIDENCE.keys())


def current(home):
    return _encode(inspect('/', str(home)))


def describe(raw_bytes):
    markers = _decode(raw_bytes)
    lines = ['Home Pi   /   Read-only check']
    lines.extend('  ' + text for key, text in SYSTEM.items() if key in markers)
    if markers & EVIDENCE.keys():
        lines.append('Possible prior setup')
        lines.extend('  ' + text for key, text in EVIDENCE.items() if key in markers)
        lines.append('Inventory the original installation and verify an off-device backup before migration.')
    else:
        lines.append('No Home Pi markers at the checked locations. Other users, paths and drives may contain data.')
    lines.append('Keep the original card intact. No login, account, service or backup was verified.')
    return '\n'.join(lines)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args not in ([], ['--summary']) or os.geteuid() == 0 or sys.platform != 'linux':
        print('Run on the Pi as the regular owner, with --summary for a readable report.', file=sys.stderr)
        return 1
    try:
        raw = current(pwd.getpwuid(os.geteuid()).pw_dir)
        print(describe(raw) if args else raw.decode('ascii'))
        return 0
    except (OSError, KeyError, ValueError):
        print('Could not check the installation. Keep the card intact.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
