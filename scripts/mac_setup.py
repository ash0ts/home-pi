"""Open a verified Pi setup session from this Mac without saving a login or credentials."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from lib import first_boot as boot

LAN = tuple(ipaddress.IPv4Network(network) for network in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


def destination(user, address):
    if user == 'root' or not re.fullmatch('[a-z_][a-z0-9_-]{0,31}', user):
        raise boot.SetupError('Enter the regular username you chose in Imager.')
    try:
        ip = ipaddress.IPv4Address(address)
        if any(ip in network and ip not in (network.network_address, network.broadcast_address) for network in LAN):
            return f'{user}@{ip}'
    except ValueError:
        pass
    raise boot.SetupError('Use the Pi’s private Ethernet IPv4 address from your router.')


def local_build():
    revision = boot.check_checkout(ROOT)
    return revision, boot.check_bundle(ROOT, ROOT / 'local' / boot.BUNDLE, revision)


def session(target, revision, action, *, data=None, first=False):
    # Ignore client aliases, third-party proxies, additional forwards and shared master connections.
    tty = action in ('git', 'guide')
    args = ['ssh', '-F', '/dev/null', '-e', 'none', '-o', 'ForwardAgent=no',
            '-o', 'PreferredAuthentications=publickey', '-o', 'ConnectTimeout=12',
            '-o', 'ServerAliveInterval=20', '-o', 'ServerAliveCountMax=3',
            '-o', 'StrictHostKeyChecking=' + ('ask' if first else 'yes'), '-tt' if tty else '-T']
    if action == 'guide':
        args += ['-o', 'ExitOnForwardFailure=yes', '-L', '127.0.0.1:13001:127.0.0.1:3001',
                 '-L', '127.0.0.1:18081:127.0.0.1:8081']
    script = Path(boot.__file__).read_text()
    command = shlex.join(['python3', '-I', '-B', '-c', script, action, revision])
    result = subprocess.run([*args, target, command], input=None if tty else data or b'',
                            stdout=None if tty else subprocess.PIPE,
                            timeout={'guide': 28800, 'git': 1500}.get(action, 240))
    if result.returncode:
        if action == 'guide' and result.returncode != 255:
            raise boot.SetupError('Guide paused. Follow the Pi’s last instruction, then reopen the launcher to resume.')
        raise boot.SetupError('Setup stopped. Check SSH, the Pi identity, key and port availability. Reopen to resume.')
    return result.stdout.strip() if result.stdout else None


def confirm(task):
    return input(task + ' [y/N] ').strip().lower() in ('y', 'yes')


def launch(target):
    revision, data = local_build()
    print(f'Home Pi {revision[:7]}  •  {target}')
    print('Check the Pi address and SSH fingerprint. Stop on an unexpected key change.')
    print('Use a default SSH key or load your key in the Mac SSH agent. Host aliases and saved forwards are ignored.')
    if not confirm('Connect with your Mac SSH key and check the Pi?'):
        return
    state = session(target, revision, 'check', first=True)
    print('Pi platform, tunnel device and disk space checked.')
    if state == b'git':
        if not confirm('Install missing Git on the Pi using its configured apt repositories?'):
            return
        session(target, revision, 'git')
        state = session(target, revision, 'check')
    if state == b'copy':
        if not confirm('Copy only the reviewed code bundle into a new ~/home-pi on this Pi?'):
            return
        session(target, revision, 'copy', data=data)
    elif state != b'ready':
        raise boot.SetupError('Unexpected Pi response. Check the login and inspect ~/home-pi before retrying.')
    print('Verified ~/home-pi. Temporary Mac-only ports 13001 (Kuma) and 18081 (Pi-hole) close on SSH exit.')
    if confirm('Open both local tunnels and begin guided setup?'):
        session(target, revision, 'guide')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--dry-run', action='store_true', help='Show the stages offline without reading settings or connecting.')
    args = parser.parse_args(argv)
    if args.dry_run:
        print('Offline preview. Verify the local build, check SSH, ARM64, TUN and storage, offer Git if missing, '
              'copy or resume a matching checkout, then offer two loopback admin tunnels and ./pi guide --from-mac.')
        return 0
    try:
        if os.geteuid() == 0 or not all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)):
            raise boot.SetupError('Open this launcher as your Mac user in an interactive Terminal.')
        print('Home Pi setup   /   Open after booting the Pi on Ethernet.\nPress Return at any confirmation to pause.')
        target = destination(input('Pi username from Imager: ').strip(), input('Pi LAN address from router: ').strip())
        launch(target)
        return 0
    except boot.SetupError as exc:
        print(exc, file=sys.stderr)
    except (EOFError, KeyboardInterrupt):
        print('\nPaused. Reopen the launcher to check progress.')
    except (OSError, subprocess.SubprocessError, ValueError):
        print('Setup paused. Check Git and OpenSSH on the Mac, the bundle and Pi connection, then reopen.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
