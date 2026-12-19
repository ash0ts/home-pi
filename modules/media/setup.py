#!/usr/bin/env python3
"""Prepare Media settings or explicitly replace one password without starting services."""
import argparse
import getpass
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import warnings

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from access import owned_routes, read_private_json
from lib.config import ROOT, PROJECT_RE, ConfigError, atomic_write, command_lock, load_env, reject_root
from lib.recovery import private_file
from service_config import MEDIA_CONFIG, media_auth, validate_media_secrets, validate_services, wireguard_key


FILES = {
    'media_wireguard_private_key': ('MEDIA_WIREGUARD_KEY_FILE', './local/media-wireguard.key'),
    'media_owner_auth': ('MEDIA_OWNER_AUTH_FILE', './local/media-owner.htpasswd'),
    'media_player_auth': ('MEDIA_PLAYER_AUTH_FILE', './local/media-player.htpasswd'),
}


def preflight():
    path = ROOT / '.env'
    private_file(path, 'Existing .env')
    env = load_env(path)
    validate_services(env, ['media-gateway'])
    if (not PROJECT_RE.fullmatch(env.get('COMPOSE_PROJECT_NAME', ''))
            or path.stat().st_uid != os.getuid()
            or (int(env['PUID']), int(env['PGID'])) != (os.getuid(), os.getgid())):
        raise ConfigError('Use the existing project account that owns .env and matches PUID and PGID.')
    if any((ROOT / name).is_symlink() for name in ('.context', 'local', 'torrserver')):
        raise ConfigError('Media setup refuses symlinked state directories.')
    local = ROOT / 'local'
    destinations = [ROOT / MEDIA_CONFIG, *(ROOT / target for _, target in FILES.values())]
    prior = 'Media settings or state already exist. Recover the previous configuration instead of replacing it.'
    if any(k.startswith('MEDIA_') for k in env) or any(p.is_symlink() or p.exists() for p in destinations):
        raise ConfigError(prior)
    for marker, field in [('selection.json', 'modules'), ('current-deployment.json', 'services'),
                          ('last-full-backup.json', 'services'), ('access-enrollment.json', 'services')]:
        record = read_private_json(local / marker, {field: []})
        if not isinstance(record, dict) or not isinstance(record.get(field), (list, dict)):
            raise ConfigError('Check the private selection and deployment records before media setup.')
        if any(name in record[field] for name in ('media', 'media-vpn', 'media-gateway', 'torrserver')):
            raise ConfigError(prior)
    if any(row['service'] in ('media-gateway', 'torrserver') for row in owned_routes(local / 'routes-owned.json')):
        raise ConfigError(prior)
    return path.read_bytes(), env


def password(role):
    value = getpass.getpass(f'New {role} password (16–128 printable ASCII characters): ')
    if not (16 <= len(value) <= 128 and value.isascii() and value.isprintable() and value.strip() == value):
        raise ConfigError('Use 16–128 printable ASCII characters without leading or trailing spaces.')
    if getpass.getpass(f'Confirm {role} password: ') != value:
        raise ConfigError('Password confirmation did not match.')
    return value


def password_hash(value, salt=None):
    args = ['openssl', 'passwd', '-6']
    if salt is not None:
        args.extend(['-salt', salt.decode('ascii')])
    result = subprocess.run([*args, '-stdin'], input=value.encode() + b'\n',
                            env={'PATH': os.environ.get('PATH', os.defpath)}, capture_output=True,
                            check=True, timeout=15)
    return result.stdout.rstrip(b'\n')


def credentials():
    if not sys.stdin.isatty():
        raise ConfigError('Run setup from an interactive terminal with hidden input.')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        key = getpass.getpass('Dedicated media Mullvad WireGuard private key: ').strip()
        address = getpass.getpass('IPv4 address including /32 for the same device: ').strip()
        owner, player = password('owner'), password('player')
    if owner == player:
        raise ConfigError('Choose different owner and player passwords.')
    data = {'media_wireguard_private_key': key.encode() + b'\n'}
    for role, value in [('owner', owner), ('player', player)]:
        data[f'media_{role}_auth'] = role.encode() + b':' + password_hash(value) + b'\n'
    return address, data


def existing_logins():
    env = load_env()
    if (env.get('PUID') != str(os.getuid()) or env.get('PGID') != str(os.getgid())
            or (ROOT / '.context').is_symlink() or (ROOT / 'local').is_symlink()):
        raise ConfigError('Use the original project account and private directories.')
    paths = {}
    for role in ('owner', 'player'):
        name = f'media_{role}_auth'
        path = ROOT / env.get(FILES[name][0], '')
        private_file(path, 'Existing media login')
        if path.resolve() != path or path.stat().st_nlink != 1:
            raise ConfigError('Refusing to replace a linked media login.')
        paths[name] = path
    return paths, {role: media_auth(env, paths, role) for role in ('owner', 'player')}


def rotate_password(role, dry_run):
    reject_root()
    original = existing_logins()
    if dry_run:
        print(f'Dry run: would replace only the {role} login. Recreation is a separate command.')
        return
    if not sys.stdin.isatty():
        raise ConfigError('Use an interactive terminal with hidden input.')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        value = password(role)
    paths, hashes = original
    for previous in hashes.values():
        if secrets.compare_digest(previous, password_hash(value, previous.split(b'$')[2])):
            raise ConfigError('Choose a new password distinct from both existing logins.')
    name = f'media_{role}_auth'
    replacement = role.encode() + b':' + password_hash(value) + b'\n'
    with command_lock():
        if existing_logins() != original:
            raise ConfigError('Login settings changed. Review the private files and retry.')
        with tempfile.TemporaryDirectory(dir=paths[name].parent) as temp:
            staged = Path(temp) / 'login'
            atomic_write(staged, replacement)
            media_auth(load_env(), {name: staged}, role)
            os.replace(staged, paths[name])
    print('Password file changed. Gateways may still accept the old password on new requests. '
          'Run ./pi recreate media and verify both logins before restoring access.')


def setup(dry_run=False):
    reject_root()
    original, env = preflight()
    if dry_run:
        print('Dry run: would prepare three private media files and append settings to .env. No changes.')
        return
    address, data = credentials()
    settings = dict(FILES.values(), MEDIA_WIREGUARD_ADDRESSES=address, MEDIA_SERVER_COUNTRIES='')
    with command_lock():
        if preflight()[0] != original:
            raise ConfigError('Configuration changed during setup. Review the changes and retry.')
        local = ROOT / 'local'
        local.mkdir(mode=0o700, exist_ok=True)
        browser_key = None
        if 'browser' in read_private_json(local / 'selection.json', {'modules': []})['modules']:
            path = ROOT / env.get('GLUETUN_WIREGUARD_KEY_FILE', '')
            private_file(path, 'Existing browser WireGuard key')
            browser_key = wireguard_key(env, {'browser_wireguard_private_key': path}, 'browser', 'WIREGUARD_ADDRESSES')
        with tempfile.TemporaryDirectory(dir=local) as directory:
            staged = {name: Path(directory) / name for name in FILES}
            for name, path in staged.items():
                atomic_write(path, data[name])
            validate_media_secrets({**env, **settings}, staged, browser_key)
            additions = ''.join(f'{k}={v}\n' for k, v in settings.items()).encode()
            separator = b'' if original.endswith(b'\n') else b'\n'
            # Hard links publish complete 0600 files atomically and refuse to
            # overwrite a destination even if it appeared after preflight.
            env_path = ROOT / '.env'
            updated = original + separator + additions
            destinations = {ROOT / target: staged[name] for name, (_, target) in FILES.items()}
            try:
                for target, source in destinations.items():
                    os.link(source, target)
                private_file(env_path, 'Existing .env')
                if env_path.read_bytes() != original:
                    raise ConfigError('Private configuration changed during setup. Review the changes and retry.')
                atomic_write(env_path, updated)
            except BaseException:
                # An interrupt can arrive just after the last atomic replace.
                if not env_path.is_symlink() and env_path.is_file() and env_path.read_bytes() == updated:
                    raise
                for target, source in destinations.items():
                    if not target.is_symlink() and target.exists() and target.samefile(source):
                        target.unlink()
                raise
    print('Private media settings prepared. No services started. Review ./pi plan --enable media.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--rotate-password', choices=('owner', 'player'))
    args = parser.parse_args(argv)
    try:
        if args.rotate_password:
            rotate_password(args.rotate_password, args.dry_run)
        else:
            setup(args.dry_run)
        return 0
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print('Media setup cancelled or hidden input unavailable.', file=sys.stderr)
    except (OSError, ValueError, subprocess.SubprocessError):
        print('Media setup failed. Check private files and OpenSSL support for passwd -6.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
