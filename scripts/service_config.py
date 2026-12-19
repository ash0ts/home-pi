"""Validate only the services selected in the rendered Compose model."""
import base64
import binascii
import ipaddress
import os
import re
from pathlib import Path
from configure import valid_app_key
from lib.config import ROOT, ConfigError, atomic_write, docker
from lib.recovery import private_file

MEDIA_CONFIG = 'torrserver/config'
PRIVATE_STATE = (('torrserver', MEDIA_CONFIG), ('anime', 'anime/data'),
                 ('private-chat', 'local/anime-web/chat'),
                 ('anime', 'local/anime-web'), ('anime-bridge', 'local/anime-rpc'))


def active_file_secrets(model, services=None):
    """Return only referenced Compose secrets, after checking private source files."""
    selected = set(model.get('services', {})) if services is None else set(services)
    names = {item if isinstance(item, str) else item['source']
             for name, spec in model.get('services', {}).items() if name in selected
             for item in spec.get('secrets', [])}
    result = {}
    for name in sorted(names):
        spec = model.get('secrets', {}).get(name, {})
        if not isinstance(spec.get('file'), str) or not spec['file'] or spec.get('external'):
            raise ConfigError('Active Compose secrets must use private file sources so they can be backed up.')
        path = Path(spec['file'])
        if not path.is_absolute():
            path = ROOT / path
        private_file(path, 'Active Compose secret source')
        result[name] = path
    return result


def verify_secret_mounts(model, service, mounts, container_id):
    """Check bind identity on the supported native Linux host without reading the mounted secret."""
    spec = model['services'][service]
    files = active_file_secrets(model, [service])
    error = 'Private mounts differ from the configured files. Review credentials and recreate the affected services.'
    expected = {}
    for entry in spec.get('secrets', []):
        entry = {'source': entry} if isinstance(entry, str) else entry
        name = entry['source']
        # Compose normalizes short syntax to an absolute container path.
        target = entry.get('target', name)
        if not isinstance(target, str):
            raise ConfigError(error)
        target = target.removeprefix('/run/secrets/')
        if not re.fullmatch(r'[a-z0-9_-]+', target) or target in expected:
            raise ConfigError(error)
        expected[target] = files[name]
    if not isinstance(mounts, list) or any(not isinstance(m, dict) for m in mounts):
        raise ConfigError(error)
    active = [m for m in mounts if m.get('Destination') == '/run/secrets'
              or str(m.get('Destination', '')).startswith('/run/secrets/')]
    if len(active) != len(expected):
        raise ConfigError(error)
    for target, source in expected.items():
        destination = '/run/secrets/' + target
        matches = [m for m in active if m['Destination'] == destination]
        info = source.stat()
        owner = str(spec.get('user', os.geteuid())).split(':')[0]
        if not re.fullmatch(r'[0-9]{1,10}', owner):
            raise ConfigError(error)
        uid = int(owner)
        if (len(matches) != 1 or matches[0].get('Type') != 'bind' or matches[0].get('RW') is not False
                or matches[0].get('Source') != str(source) or source.resolve() != source
                or info.st_uid != uid or info.st_nlink != 1):
            raise ConfigError(error)
        # Docker inspect still reports the same path after os.replace(). A
        # running bind can pin the old inode until the consumer is recreated.
        if container_id is not None:
            result = docker('exec', container_id, 'stat', '-Lc', '%d:%i:%a:%u', destination,
                            check=False, timeout=8)
            if result.returncode or result.stdout.strip() != f'{info.st_dev}:{info.st_ino}:600:{uid}':
                raise ConfigError(error)


def wireguard_key(env, secrets, module, address_name):
    try:
        raw = secrets[f'{module}_wireguard_private_key'].read_bytes().strip()
        key = base64.b64decode(raw, validate=True)
        address = env.get(address_name, '')
        if len(key) != 32 or '/' not in address:
            raise ValueError()
        interface = ipaddress.IPv4Interface(address)
        if module == 'media' and (not address.endswith('/32') or interface.ip.is_unspecified
                                  or interface.ip.is_loopback or interface.ip.is_multicast
                                  or interface.ip.is_link_local or interface.ip.is_reserved):
            raise ValueError()
        return key
    except (KeyError, OSError, ValueError, binascii.Error):
        cidr = 'IPv4 /32' if module == 'media' else 'IPv4 interface CIDR'
        raise ConfigError(f'{module.capitalize()} VPN requires a private base64 WireGuard key encoding 32 bytes and its actual {cidr} in {address_name}. Existing credentials were preserved.') from None


def validate_browser_vpn(env, model, secrets):
    if 'gluetun' in model.get('services', {}):
        return wireguard_key(env, secrets, 'browser', 'WIREGUARD_ADDRESSES')


def media_auth(env, secrets, role):
    # Compose mounts local file secrets with their host ownership. Only the
    # configured non-root gateway user can read these mode-0600 credentials.
    try:
        path = secrets[f'media_{role}_auth']
        info = path.stat()
        if info.st_uid != int(env['PUID']) or info.st_size > 128:
            raise ValueError()
        name, _, password = path.read_bytes().partition(b':')
        if name != role.encode() or not re.fullmatch(rb'\$6\$[./0-9A-Za-z]{1,16}\$[./0-9A-Za-z]{86}\n?', password):
            raise ValueError()
        return password.rstrip(b'\n')
    except (KeyError, OSError, ValueError):
        raise ConfigError(f'Media {role} authentication requires a file owned by PUID with one {role} entry from openssl passwd -6.') from None


def validate_service_secrets(env, model):
    secrets = active_file_secrets(model)
    browser_key = validate_browser_vpn(env, model, secrets)
    if 'media-vpn' in model.get('services', {}):
        validate_media_secrets(env, secrets, browser_key)


def validate_media_secrets(env, secrets, browser_key=None):
    media_key = wireguard_key(env, secrets, 'media', 'MEDIA_WIREGUARD_ADDRESSES')
    # Never read credentials of a disabled module. Compare both decoded keys
    # when active, including copies under different names.
    browser_path = env.get('GLUETUN_WIREGUARD_KEY_FILE')
    media_path = env.get('MEDIA_WIREGUARD_KEY_FILE', secrets['media_wireguard_private_key'])
    same_path = browser_path and os.path.abspath(ROOT / browser_path) == os.path.abspath(ROOT / media_path)
    same_ip = env['MEDIA_WIREGUARD_ADDRESSES'].split('/')[0] == env.get('WIREGUARD_ADDRESSES', '').split('/')[0]
    if media_key == browser_key or same_path or same_ip:
        raise ConfigError('Media requires its own Mullvad device. Use a different WireGuard key and address from the browser.')
    if media_auth(env, secrets, 'owner') == media_auth(env, secrets, 'player'):
        raise ConfigError('Use distinct media owner and player credentials.')


def check_compose_version(value):
    match = re.search(r'(\d+)\.(\d+)\.(\d+)', value)
    if not match or tuple(map(int, match.groups())) < (2, 24, 0):
        raise ConfigError('Compose 2.24.0 or newer is required for supported model and bounded readiness commands.')


def check_engine_version(value):
    # Earlier engines can expose ports published to localhost to peers on the same LAN.
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)(?:[-+~][\w.+~-]+)?', value.strip())
    if (not match or int(match[1]) < 28
            or re.search(r'[-~.](?:alpha|beta|rc|dev|pre)', value, re.I)):
        raise ConfigError('Docker Engine 28.0.0 or newer is required for loopback publishing. Check the server version before starting services.')


def check_docker_versions():
    check_engine_version(docker('version', '--format', '{{.Server.Version}}').stdout)
    check_compose_version(docker('compose', 'version', '--short').stdout)


def validate_dns_mode(env):
    mode = env.get('PIHOLE_LISTENING_MODE', 'local').lower()
    if mode not in {'local', 'all'}:
        raise ConfigError('PIHOLE_LISTENING_MODE must be local or all. Existing configuration was preserved.')
    if mode == 'all' and env.get('ACK_REMOTE_DNS') != 'yes':
        raise ConfigError('Remote DNS requires ACK_REMOTE_DNS=yes after reviewing docs/network.md and the actual firewall/tailnet boundaries. No network policy was changed.')
    return mode


def validate_services(env, services):
    selected = set(services)
    if 'pihole' in selected:
        validate_dns_mode(env)
        if not env.get('PIHOLE_PASSWORD') or not env.get('PIHOLE_DNS'):
            raise ConfigError('Pi-hole requires PIHOLE_PASSWORD and PIHOLE_DNS in private configuration.')
        custom = ROOT / 'pihole' / 'etc-dnsmasq.d'
        if custom.is_dir() and any(custom.iterdir()) and env.get('PIHOLE_CUSTOM_DNSMASQ') != 'true':
            raise ConfigError('Existing custom dnsmasq files found. Review them and explicitly set PIHOLE_CUSTOM_DNSMASQ=true to retain their effect before migration.')
    if 'speedtest-tracker' in selected and not valid_app_key(env.get('SPEEDTEST_APP_KEY', '')):
        raise ConfigError('Selected Speedtest requires a valid existing APP_KEY. Back up and follow encryption-key migration; do not rotate it silently.')
    if selected & {'speedtest-tracker', 'webtop', 'syncthing', 'torrserver', 'media-gateway', 'anime', 'anime-bridge', 'anime-gateway', 'private-chat'}:
        for key in ('PUID', 'PGID'):
            if not env.get(key, '').isdigit() or int(env[key]) == 0:
                raise ConfigError(f'{key} must identify the non-root application owner.')
    if 'homer' in selected:
        for key in ('PUID', 'PGID'):
            if key in env and (not env[key].isdigit() or int(env[key]) == 0):
                raise ConfigError(f'{key} must identify the non-root application owner.')
    if 'webtop' in selected and not env.get('WEBTOP_PASSWORD'):
        raise ConfigError('Selected Webtop requires a private WEBTOP_PASSWORD.')


def check_ownership(env, services):
    uid, gid = int(env.get('PUID', 1000)), int(env.get('PGID', 1000))
    if set(services) & {'anime', 'anime-bridge', 'anime-gateway', 'private-chat', 'media-gateway', 'torrserver'}:
        if uid != os.geteuid():
            raise ConfigError('The release and config owner must match PUID. Run as the configured owner.')
        local = ROOT / 'local'
        if local.is_symlink() or (local.exists() and (not local.is_dir() or local.stat().st_uid != uid
                                                     or local.stat().st_mode & 0o022)):
            raise ConfigError('Private runtime paths need an owner-controlled local directory, without symlinks.')
    for service, path in [('homer', 'homer/assets'), ('speedtest-tracker', 'speedtest-tracker/config'),
                          ('webtop', 'webtop/config'), ('syncthing', 'syncthing'), *PRIVATE_STATE]:
        if service not in services:
            continue
        target = ROOT / path
        if (service, path) in PRIVATE_STATE and (target.parent.is_symlink() or target.is_symlink()):
            raise ConfigError(f'{service} configuration cannot use symlinks. Inspect the existing state before continuing.')
        if target.exists():
            stat = target.stat()
            if (service, path) in PRIVATE_STATE and (not target.is_dir() or stat.st_mode & 0o777 != 0o700):
                raise ConfigError(f'{service} configuration requires a directory with mode 0700. Inspect permissions before continuing.')
            if (stat.st_uid, stat.st_gid) != (uid, gid):
                raise ConfigError(f'{service} config owner differs from PUID/PGID. Back up, inspect and deliberately repair ownership before recreation.')


HOMER_SEEDS = (('docs/household/homer.example.yml', 'config.yml'),
               ('docs/guide/household.pdf', 'home-help.pdf'),
               ('docs/guide/index.html', 'guide.html'))


def seed_homer_assets():
    """Seed an empty Homer assets directory with offline household defaults; never overwrite."""
    assets = ROOT / 'homer/assets'
    if not assets.is_dir() or assets.is_symlink() or (assets / 'config.yml').exists():
        return
    for source_rel, target_name in HOMER_SEEDS:
        source = ROOT / source_rel
        target = assets / target_name
        if source.is_file() and not source.is_symlink() and not target.exists():
            atomic_write(target, source.read_bytes(), 0o644)


def prepare_bind_directories(model, env):
    """New bind paths only; never recursively chmod/chown an existing database."""
    check_ownership(env, model['services'])
    if 'private-chat' in model['services']:
        from lib.chat_model import verify
        verify(ROOT)
        # The socket lives below the existing Library web mount. Never
        # create that parent with a permissive default or follow a symlink.
        check_ownership(env, {'anime'})
        (ROOT / 'local/anime-web').mkdir(mode=0o700, exist_ok=True)
    private = {ROOT / path for _, path in PRIVATE_STATE}
    for service in model['services'].values():
        for mount in service.get('volumes', []):
            if mount['type'] != 'bind' or mount.get('read_only'):
                continue
            target = Path(mount['source'])
            if target.is_relative_to(ROOT) and not target.exists():
                target.mkdir(parents=True, mode=0o700 if target in private else 0o755)
    check_ownership(env, model['services'])
    if 'homer' in model['services']:
        seed_homer_assets()
