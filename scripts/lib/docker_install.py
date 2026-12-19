"""Explicit first install from Docker's signed Debian repository. No upgrade path."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import urllib.request

from lib.config import ConfigError, ROOT
from lib.deployment import has_installation_records

APT = Path('/etc/apt')
SOURCE = APT / 'sources.list.d/home-pi-docker.sources'
REPO = 'https://download.docker.com/linux/debian'
# Reviewed public Debian signing key. A change requires a new review.
DEBIAN_SIGNING_SHA256 = '1500c1f56fa9e26b9b8f42452a553675796ade0807cdce11975eb98170b3a570'
PACKAGES = ('docker-ce', 'docker-ce-cli', 'containerd.io', 'docker-buildx-plugin', 'docker-compose-plugin')


def repository(codename):
    if codename not in ('bookworm', 'trixie'):
        raise ConfigError('Use the Docker Debian instructions in docs/setup.md for this OS release.')
    with urllib.request.urlopen(REPO + '/gpg', timeout=20) as response:
        key = response.read(16385)
    if hashlib.sha256(key).hexdigest() != DEBIAN_SIGNING_SHA256:
        raise ConfigError('Docker signing key differs from the reviewed key. No APT source written.')
    armor = ''.join(' ' + (line or '.') + '\n' for line in key.decode('ascii').splitlines())
    return (f'Types: deb\nURIs: {REPO}\nSuites: {codename}\nComponents: stable\n'
            f'Architectures: arm64\nSigned-By:\n{armor}').encode('ascii')


def check_host():
    if (shutil.which('docker') or (ROOT / '.env').exists() or (ROOT / '.env').is_symlink()
            or has_installation_records(ROOT) or any(Path(p).exists() for p in (
                '/var/lib/docker', '/var/lib/containerd', '/etc/docker', '/run/docker.sock'))):
        raise ConfigError('Docker installation is for a fresh host only. Review existing state in docs/setup.md.')
    release = Path('/etc/os-release').read_text().splitlines()
    fields = {key: value.strip('"') for key, sep, value in (line.partition('=') for line in release) if sep}
    architecture = subprocess.run(['dpkg', '--print-architecture'], capture_output=True, check=True,
                                  text=True, timeout=10).stdout.strip()
    if fields.get('ID') not in ('debian', 'raspbian') or architecture != 'arm64':
        raise ConfigError('The guided Docker install requires 64-bit Debian or Raspberry Pi OS.')
    for entry in [APT / 'sources.list', *SOURCE.parent.glob('*.list'), *SOURCE.parent.glob('*.sources')]:
        if entry != SOURCE and entry.is_file() and b'download.docker.com' in entry.read_bytes():
            raise ConfigError('A Docker APT source already exists. Follow docs/setup.md without replacing it.')
    suite = fields.get('VERSION_CODENAME')
    if suite not in ('bookworm', 'trixie'):
        raise ConfigError('Use the Docker Debian instructions in docs/setup.md for this OS release.')
    return suite


def publish_source(content):
    # Only in the root-owned APT directory. Link without replacement, including on a race.
    if SOURCE.is_symlink() or SOURCE.exists():
        if (not SOURCE.is_symlink() and SOURCE.is_file() and SOURCE.stat().st_uid == 0
                and not SOURCE.stat().st_mode & 0o022 and SOURCE.read_bytes() == content):
            return  # Resume after an interrupted package installation.
        raise ConfigError('An existing APT source differs. It was preserved.')
    temp = subprocess.run(['sudo', 'mktemp', str(SOURCE.parent / '.home-pi.XXXXXXXX')],
                          check=True, stdout=subprocess.PIPE, text=True, timeout=90).stdout.strip()
    if Path(temp).parent != SOURCE.parent or not re.fullmatch(r'\.home-pi\.[A-Za-z0-9]{8}', Path(temp).name):
        raise ConfigError('Could not safely stage the Docker repository.')
    try:
        subprocess.run(['sudo', 'tee', temp], input=content, stdout=subprocess.DEVNULL, check=True, timeout=90)
        subprocess.run(['sudo', 'chmod', '0644', temp], check=True, timeout=90)
        subprocess.run(['sudo', 'ln', '-T', temp, str(SOURCE)], check=True, timeout=90)
    finally:
        subprocess.run(['sudo', 'unlink', temp], check=True, timeout=90)


def install():
    suite = check_host()
    publish_source(repository(suite))
    subprocess.run(['sudo', 'apt-get', 'update', '--error-on=any'], check=True, timeout=600)
    subprocess.run(['sudo', 'apt-get', 'install', '--no-remove', '--no-upgrade', '-y', *PACKAGES],
                   check=True, timeout=1200)
