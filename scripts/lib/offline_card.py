"""Check a trusted original card from a separate Pi OS Lite boot. Never mount it."""
import json
import os
import re
import select
import stat
import subprocess
import sys
import time

from lib import prior_install as prior


_ENV = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'}
_COLUMNS = 'NAME,TYPE,SIZE,TRAN,RM,FSTYPE,MOUNTPOINTS,UUID,MAJ:MIN'


class Stop(Exception):
    """Only fixed, non-sensitive messages may be shown on the terminal."""


def _output(argv, limit):
    # debugfs can include private metadata in either stream. Keep it bounded,
    # in memory, and away from the terminal even for a damaged filesystem.
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, cwd='/', env=_ENV) as child:
        data = bytearray()
        deadline = time.monotonic() + 8
        try:
            while time.monotonic() < deadline and len(data) <= limit:
                remaining = max(0, deadline - time.monotonic())
                if not select.select([child.stdout], [], [], remaining)[0]:
                    break
                part = os.read(child.stdout.fileno(), 8192)
                if not part:
                    if child.wait(timeout=max(0, deadline - time.monotonic())) == 0:
                        return bytes(data)
                    break
                data.extend(part)
        finally:
            if child.poll() is None:
                child.kill()
    raise Stop('Storage check failed. Check lsblk, e2fsprogs, sudo access and the reader.')


def _devices():
    rows = json.loads(_output(['/usr/bin/lsblk', '--json', '--bytes', '--tree', '--output', _COLUMNS],
                              256 * 1024))['blockdevices']
    devices = {row['name']: row for row in rows}
    roots = [p for row in rows for p in row.get('children', [])
             if isinstance(p['mountpoints'], list) and '/' in p['mountpoints']]
    if len(devices) != len(rows) or len(roots) != 1:
        raise Stop('Cannot identify the running system drive. Stop and check the separate boot drive.')
    return devices


def _identify(before, after):
    extra = after.keys() - before.keys()
    if len(extra) != 1 or any(after.get(key) != row for key, row in before.items()):
        raise Stop('Expected exactly one new reader. Leave the boot drive connected and retry.')
    name, = extra
    disk = after[name]
    if (not re.fullmatch('sd[a-z]', name) or disk['type'] != 'disk' or disk['tran'] != 'usb'
            or disk['rm'] != 1 or disk['fstype'] is not None
            or not 240_000_000_000 <= disk['size'] <= 270_000_000_000
            or len(disk.get('children', [])) != 2):
        raise Stop('Expected one removable USB reader with a 256 GB Pi card.')
    boot, root = disk['children']
    if (boot['name'] != name + '1' or root['name'] != name + '2'
            or boot['fstype'] != 'vfat' or root['fstype'] != 'ext4'
            or not 64 * 1024**2 <= boot['size'] <= 2 * 1024**3
            or not 1024**3 <= root['size'] <= disk['size'] - boot['size']
            or any(p['type'] != 'part' or p.get('children') or not p['uuid'] for p in (boot, root))):
        raise Stop('Expected the standard Pi boot and Linux partitions. Leave this card intact.')
    for row in (disk, boot, root):
        if row['mountpoints'] != [None]:
            raise Stop('Storage mounted or mount state unknown. Stop. Do not unplug mounted storage.')
        device = os.lstat('/dev/' + row['name'])
        if (not stat.S_ISBLK(device.st_mode)
                or row['maj:min'] != f'{os.major(device.st_rdev)}:{os.minor(device.st_rdev)}'):
            raise Stop('Unexpected device identity. Leave the original card intact.')
    # A reader can keep the same name after a card swap. Also bind this
    # observation to the kernel's media change sequence and both partitions.
    with open('/sys/block/' + name + '/diskseq', 'rb') as f:
        sequence = f.read(32).strip()
    if not sequence.isdigit():
        raise Stop('Cannot verify the USB media change counter.')
    return disk, sequence


def _metadata(device, path, directory):
    result = _output(['/usr/bin/sudo', '-n', '--', '/usr/sbin/debugfs', '-c', '-R', 'stat ' + path, device],
                     64 * 1024).splitlines()
    if len(result) >= 2 and re.fullmatch(rb'debugfs [0-9.]+ \([^()]+\)', result[0]):
        if len(result) == 2 and result[1].strip() == path.encode() + b': File not found by ext2_lookup':
            return False
        expected = b'directory' if directory else b'regular'
        if re.match(rb'Inode: +[0-9]+ +Type: +' + expected + rb' +Mode:', result[1]):
            return True
    raise Stop('Unexpected filesystem response, link or file type. Preserve the card for recovery.')


def _inspect(device, user, recheck):
    cache = {}

    def seen(path, directory=False):
        if path not in cache:
            # Check every parent before requesting its child. Never traverse a link.
            parent = path.rpartition('/')[0]
            if parent and not seen(parent, True):
                return False
            recheck()
            cache[path] = _metadata(device, path, directory)
        return cache[path]

    if not seen('/etc/debian_version') or not seen('/etc/rpi-issue'):
        raise Stop('Could not confirm a Raspberry Pi OS installation on that card.')
    home = '/home/' + user
    if not seen(home, True):
        raise Stop('Old home directory not found. Verify the original username. Do not reimage.')
    # FAT partition layout alone does not prove the boot files are intact.
    markers = {'debian', 'pi_os'}
    for key, paths in (
        ('mullvad', ('/etc/mullvad-vpn', '/var/cache/mullvad-vpn')),
        ('host_ts', ('/var/lib/tailscale',)), ('pihole', ('/etc/pihole',)),
        ('docker', ('/var/lib/docker', '/var/lib/containerd')),
    ):
        if any(seen(p, True) for p in paths):
            markers.add(key)
    if seen('/etc/apt/sources.list.d/mullvad.list'):
        markers.add('mullvad')
    for base in (home, home + '/home-pi', home + '/homepi', home + '/HomePi', home + '/Home-Pi',
                 home + '/docker/home-pi', home + '/Documents/GitHub/home-pi', '/opt/home-pi', '/srv/home-pi'):
        if not seen(base, True):
            continue
        if base != home:
            markers.add('default' if base == home + '/home-pi' else 'alternate')
        elif not (any(seen(base + '/' + file) for file in prior.COMPOSE)
                  or any(seen(base + '/' + p, True) for paths in prior.DIRECTORIES.values() for p in paths)):
            continue
        for directory, checks in ((True, prior.DIRECTORIES), (False, dict(prior.FILES, compose=prior.COMPOSE))):
            for key, paths in checks.items():
                if any(seen(base + '/' + path, directory) for path in paths):
                    markers.add(key)
    recheck()
    return prior.describe(prior._encode(markers))


def main():
    try:
        if (sys.platform != 'linux' or os.geteuid() == 0 or os.uname().machine not in ('aarch64', 'arm64')
                or not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))):
            raise Stop('Use a private interactive Pi terminal as the regular owner.')
        with open('/sys/firmware/devicetree/base/model', 'rb') as f:
            if not f.read(64).startswith(b'Raspberry Pi '):
                raise Stop('Use a Raspberry Pi booted from a separate Pi OS Lite drive.')
        print('Old card check   /   Keep the original card and reader unplugged for now.')
        print('Use only your own trusted card. Boot Pi OS Lite from a spare with automatic mounting off.')
        if input('Separate boot and automount off? Type READY to check the current drives: ') != 'READY':
            return 0
        user = input('Original Pi username: ').strip()
        if user == 'root' or not re.fullmatch('[a-z_][a-z0-9_-]{0,31}', user):
            raise Stop('Enter the original regular account name.')
        before = _devices()
        input('Connect only the original 256 GB card in a USB reader. Wait a few seconds and press Return. ')
        identity = _identify(before, _devices())
        disk = identity[0]
        print(f"New USB reader   /dev/{disk['name']}   {disk['size'] / 1e9:.1f} GB   Both partitions unmounted.")
        print('Leave it connected. sudo will run read-only debugfs metadata checks on partition 2.')
        if input('Confirm this is your original card. Type CHECK to continue: ') != 'CHECK':
            return 0

        def recheck():
            if _identify(before, _devices()) != identity:
                raise Stop('The card or reader changed. Stop and verify the original media.')

        recheck()
        subprocess.run(['/usr/bin/sudo', '-v'], cwd='/', env=_ENV, check=True, timeout=90)
        print(_inspect('/dev/' + disk['name'] + '2', user, recheck))
        print('Power down the spare system normally before removing the original card.')
        return 0
    except (KeyboardInterrupt, EOFError):
        print('Check cancelled. Preserve the original card.')
        return 0
    except Stop as exc:
        print(str(exc), file=sys.stderr)
    except (ValueError, KeyError, TypeError, OSError, RecursionError, subprocess.SubprocessError):
        print('Inspection stopped. Check the Pi, spare boot drive and reader. Keep the original intact.', file=sys.stderr)
    return 1
