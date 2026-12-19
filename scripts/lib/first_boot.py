"""Shared checkout checks and standalone Raspberry Pi bootstrap, sent over SSH before Git is available."""
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile

BUNDLE = 'home-pi-media.bundle'
BRANCH = 'codex/media'
REF = 'refs/heads/' + BRANCH


class SetupError(Exception):
    """Messages safe to display without including program output or private data."""


def git(root, *args, source=subprocess.DEVNULL):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_NO_REPLACE_OBJECTS='1',
               GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0')
    command = ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false',
               '-c', 'core.fileMode=true', '-c', 'protocol.allow=never', '-c', 'protocol.file.allow=always']
    result = subprocess.run([*command, *args], cwd=root, env=env, stdin=source, capture_output=True, timeout=120)
    if result.returncode:
        raise SetupError('Git could not verify the checkout or bundle. Check your local installation and version.')
    return result.stdout.strip()


def check_checkout(root, revision=None):
    for directory in (root, root / '.git'):
        st = directory.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022:
            raise SetupError('Use an owned checkout with no links or shared write access. Keep existing data intact.')
    head = git(root, 'rev-parse', '--verify', 'HEAD^{commit}').decode('ascii')
    if (not re.fullmatch('[0-9a-f]{40}', head) or (revision is not None and revision != head)
            or git(root, 'symbolic-ref', 'HEAD') != REF.encode()
            or git(root, 'status', '--porcelain', '--untracked-files=all')
            or any(entry[:2] != b'H ' for entry in git(root, 'ls-files', '-v', '-z').split(b'\0') if entry)):
        raise SetupError('Different revision, branch or pending edits. Preserve this checkout and review docs/updates.md.')
    return head


def check_bundle(root, path, revision):
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise SetupError('Keep a matching home-pi-media.bundle with this checkout. Check the manual setup guide.')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_nlink != 1 or st.st_mode & 0o022:
            raise SetupError('Use a regular, unlinked media bundle owned by your account.')
        if git(root, 'bundle', 'list-heads', '/dev/stdin', source=f) != f'{revision} {REF}'.encode():
            raise SetupError('The media bundle does not match the reviewed branch and revision. Use the matching bundle.')
        f.seek(0)
        return f.read()


def platform_check(home):
    if os.geteuid() == 0 or not home.is_dir() or home.stat().st_uid != os.geteuid():
        raise SetupError('Connect as your regular Pi account with its own home directory.')
    if (sys.version_info < (3, 9) or platform.system() != 'Linux' or platform.machine() not in ('arm64', 'aarch64')
            or not Path('/etc/debian_version').is_file() or not Path('/dev/net/tun').is_char_device()):
        raise SetupError('Check the Pi address, Raspberry Pi OS Lite 64-bit, Python 3.9+ and /dev/net/tun.')
    disk = shutil.disk_usage(home)
    if disk.free < max(2 * 1024**3, disk.total * .20):
        raise SetupError('Leave at least 2 GiB and 20% free on the Pi filesystem before setup.')


def verify_pi(root, revision):
    check_checkout(root, revision)
    origin = Path(os.fsdecode(git(root, 'remote', 'get-url', 'origin')))
    allowed = (root / '.git' / BUNDLE, root.parent / BUNDLE)
    if origin not in allowed:
        raise SetupError('This Pi has another checkout. Use its existing installation guide. No upgrade was attempted.')
    check_bundle(root, origin, revision)


def transfer(home, root, revision, stream):
    # All staging stays on the destination filesystem. Disconnects can never expose a partial checkout.
    with tempfile.TemporaryDirectory(dir=home) as temp:
        work = Path(temp)
        bundle = work / BUNDLE
        with tempfile.NamedTemporaryFile(dir=work, delete=False) as file:
            shutil.copyfileobj(stream, file)
        os.replace(file.name, bundle)
        source = work / 'clone'
        # Keep normal tracked-file permissions for read-only container binds.
        previous = os.umask(0o022)
        try:
            git(work, 'clone', '--quiet', '--branch', BRANCH, str(bundle), str(source))
        finally:
            os.umask(previous)
        source.chmod(0o700)
        check_checkout(source, revision)
        keep = root / '.git' / BUNDLE
        os.link(bundle, source / '.git' / BUNDLE)
        git(source, 'remote', 'set-url', 'origin', str(keep))
        root.mkdir(mode=0o700)  # Exclusive reservation. Never reuse even an empty destination.
        source.rename(root)
    verify_pi(root, revision)


def remote(action, revision):
    home = Path.home()
    root = home / 'home-pi'
    platform_check(home)
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise SetupError('Invalid build ID.')
    if root.is_symlink() or root.exists():
        if not shutil.which('git') or not (root / '.git').is_dir():
            raise SetupError('Keep ~/home-pi intact. Check docs/setup.md for an existing installation.')
        verify_pi(root, revision)
        if action == 'guide':
            os.chdir(root)
            os.execv('./pi', ['./pi', 'guide', '--from-mac'])
        if action == 'check':
            print('ready')
            return
    elif action == 'check':
        print('copy' if shutil.which('git') else 'git')
        return
    elif action == 'git' and not shutil.which('git'):
        subprocess.run(['sudo', 'apt-get', 'update'], check=True, timeout=600)
        subprocess.run(['sudo', 'apt-get', 'install', '-y', '--no-upgrade', '--no-remove', 'git'],
                       check=True, timeout=600)
        return
    elif action == 'copy':
        transfer(home, root, revision, sys.stdin.buffer)
        return
    raise SetupError('The Pi changed during setup. Check ~/home-pi before reopening the assistant.')


if __name__ == '__main__':
    try:
        remote(*sys.argv[1:])
    except SetupError as exc:
        sys.exit(str(exc))
    except (OSError, subprocess.SubprocessError, ValueError):
        sys.exit('Pi setup stopped. Check Git, storage, ownership and the existing ~/home-pi path. Never delete retained data.')
