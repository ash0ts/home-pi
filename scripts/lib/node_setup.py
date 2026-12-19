"""Optional first login for the verified project node. Never replace a profile."""
import getpass
import re
import sys
import warnings

import access
from lib.config import (ROOT, ConfigError, append_missing, command_lock, docker,
                        docker_private_stdin, load_env, reject_root)

_MANUAL = 'Use the private sign-in procedure in docs/access.md, then resume setup.'
_CHANGED = 'The Pi identity or private configuration changed. Check Tailscale before resuming.'


def _node(env):
    container = access.ts_container()
    status = access.object_json(docker('exec', container, 'tailscale', 'status', '--json').stdout)
    state = status.get('BackendState')
    node = status.get('Self')
    if node is None:
        node = {}
    if not isinstance(node, dict):
        raise ConfigError('Invalid Tailscale node response.')
    if state == 'NeedsMachineAuth':
        raise ConfigError('Approve this Pi in Tailscale Machines, then resume setup. Keep the existing login.')
    if state == 'NeedsLogin':
        # An expired login can also report NeedsLogin. The pinned client returns
        # an empty JSON array only when it has no saved profiles.
        if ('TAILNET_HOSTNAME' in env or env.get('TS_AUTHKEY') or node.get('ID') or node.get('DNSName')
                or status.get('CurrentTailnet') is not None or status.get('TailscaleIPs')
                or access.owned_routes(ROOT / 'local/routes-owned.json') or access.enrolled_services()):
            raise ConfigError('Possible prior Tailscale login. Preserve the state and review docs/access.md.')
        profiles = docker('exec', container, 'tailscale', 'switch', '--list', '--json', check=False)
        if profiles.returncode:
            raise ConfigError('Could not check existing Tailscale profiles. ' + _MANUAL)
        if profiles.stdout.strip() != '[]':
            raise ConfigError('Possible prior Tailscale login. Preserve the state and review docs/access.md.')
        return container, None, None
    if state != 'Running':
        raise ConfigError('Tailscale is not ready. Check ./pi doctor --services tailscale --summary and resume.')
    name = node.get('DNSName')
    if not isinstance(name, str) or len(name) > 254 or not re.fullmatch(
            r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net\.?', name):
        raise ConfigError('Verify the Pi name in Tailscale Machines and enable MagicDNS before resuming.')
    return container, name.rstrip('.'), node.get('ID')


def _auth_key():
    if not sys.stdin.isatty():
        raise ConfigError('Sign-in needs a terminal with hidden input.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            key = getpass.getpass('Single-use Tailscale auth key (hidden): ')
    except (getpass.GetPassWarning, OSError, EOFError):
        raise ConfigError('Could not read a key privately. ' + _MANUAL) from None
    if not re.fullmatch(r'tskey-auth-[A-Za-z0-9_-]{1,256}', key):
        raise ConfigError('Expected a Tailscale auth key. ' + _MANUAL)
    return key.encode('ascii')


def ensure_node(confirm):
    """Guide Tailscale enrollment after the caller verifies the deployment and mounts."""
    reject_root()
    env = load_env()
    identity = _node(env)
    if identity[1] is None:
        if not confirm('Join this new Pi with a single-use auth key? Only proceed if it has never signed in.'):
            raise ConfigError(_MANUAL)
        # Some container runtimes prevent reopening a pipe via /dev/stdin.
        # Test that path with harmless bytes before asking for a real key.
        try:
            docker_private_stdin('exec', '-i', identity[0], 'cat', '/dev/stdin', data=b'probe', timeout=10)
        except ConfigError:
            raise ConfigError('Private input unavailable in this container. ' + _MANUAL) from None
        print('Create an auth key at https://login.tailscale.com/admin/settings/keys. '
              'Leave Reusable and Ephemeral off. Paste it only at the hidden prompt.')
        key = _auth_key()
        with command_lock():
            if load_env() != env or _node(env) != identity:
                raise ConfigError(_CHANGED)
            try:
                docker_private_stdin('exec', '-i', identity[0], 'tailscale', 'up',
                                     '--auth-key=file:/dev/stdin', '--accept-dns=false', '--timeout=30s',
                                     data=key, timeout=40)
            except ConfigError:
                raise ConfigError('Sign-in unconfirmed. Check Machines for pending approval. ' + _MANUAL) from None
            finally:
                del key
            observed = _node(env)
            if observed[0] != identity[0] or not observed[1]:
                raise ConfigError('Sign-in unconfirmed. ' + _MANUAL)
            identity = observed
    name = identity[1]
    if 'TAILNET_HOSTNAME' in env:
        if env['TAILNET_HOSTNAME'] not in (name, name + '.'):
            raise ConfigError('Existing TAILNET_HOSTNAME differs from the enrolled Pi. Review docs/access.md.')
        return
    if not confirm(f'Save {name} as TAILNET_HOSTNAME? Check the Pi under Tailscale Machines first.'):
        raise ConfigError('Hostname left unchanged. Verify this Pi in Machines before resuming.')
    with command_lock():
        if load_env() != env or _node(env) != identity:
            raise ConfigError(_CHANGED)
        append_missing(env, {'TAILNET_HOSTNAME': name})
