"""Check local Media and Library logins before making their private routes available."""
import base64
from contextlib import closing
import getpass
import http.client
import subprocess
import sys
import warnings

import backup
import doctor
import modules
import update
from lib.config import ConfigError, command_lock, load_env, reject_root


# Credentials must never follow a URL from configuration or an HTTP redirect.
_QUEUE, _PLAYBACK, _LIBRARY = 8090, 8091, 8092


def _verify_runtime(library):
    model, env = update.selected_model(), load_env()
    services = model['services']
    endpoints = {'media-gateway': (_QUEUE, 8080), 'torrserver': (_PLAYBACK, 8082)}
    if library:
        endpoints['anime-gateway'] = (_LIBRARY, 8083)
    for service, expected in endpoints.items():
        port = modules.route_backend(service, services)
        if (port.get('host_ip') != '127.0.0.1' or port.get('protocol', 'tcp') != 'tcp'
                or (int(port['published']), int(port['target'])) != expected):
            raise ConfigError('Unexpected Media ports. Review the installed Compose files before testing logins.')

    names = sorted(modules.metadata_for_services(['anime' if library else 'media']))
    project = env['COMPOSE_PROJECT_NAME']
    records = backup.inventory(model, names, project, backup.state_policy())
    update.prior_revisions(records, project=project)
    if any(not row['was_running'] or row['image_reference'] != services[row['service']]['image'] for row in records):
        raise ConfigError('Media services differ from the installed build. Check the deployment before testing logins.')
    # Doctor checks the actual bindings, VPN namespace, read-only code and live
    # secret file identities, as well as anonymous challenges and retired paths.
    if not doctor.successful(doctor.collect(env, model, names)):
        raise ConfigError('Cannot verify the local Media services. Run ./pi doctor --summary before testing logins.')


def _passwords():
    if not sys.stdin.isatty():
        raise ConfigError('Use an interactive SSH terminal for the hidden login prompts.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            values = {role: getpass.getpass(f'Existing {role} password: ') for role in ('owner', 'player')}
    except (getpass.GetPassWarning, EOFError, OSError, UnicodeError):
        raise ConfigError('Hidden input unavailable. Reconnect using an interactive SSH terminal.') from None
    if (values['owner'] == values['player'] or
            any(not (16 <= len(p) <= 128 and p.isascii() and p.isprintable() and p.strip() == p)
                for p in values.values())):
        raise ConfigError('Use the two different passwords saved during Media setup.')
    return values


def _expect(port, method, path, role, password, expected):
    with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=5)) as client:
        # Challenge on the very same socket used for the password. Fail closed
        # if the listener goes away instead of reconnecting to a different one.
        playback = port == _PLAYBACK
        realm = 'Kodi playback' if playback else 'Media owner'
        client.request('PROPFIND' if playback else 'GET', '/dav/' if playback else '/', headers={'Depth': '0'})
        with client.getresponse() as response:
            if (response.status != 401 or response.getheader('WWW-Authenticate') != f'Basic realm="{realm}"'
                    or client.sock is None or len(response.read(4097)) > 4096):
                raise ConfigError('Unexpected login challenge. Stop and check the local Media gateways.')
        client.auto_open = False
        basic = base64.b64encode(f'{role}:{password}'.encode('ascii')).decode('ascii')
        client.request(method, path, headers={'Authorization': 'Basic ' + basic, 'Depth': '1'})
        with client.getresponse() as response:
            status = response.status
        if status != expected:
            if status == 401 and expected in (200, 207):
                raise ConfigError(f'Check the {role} password in your password manager and retry.')
            raise ConfigError('Media login isolation check failed. Keep the routes private and review ./pi doctor --summary.')


def verify_logins(library=False):
    """Check both working credentials before treating either denial as evidence."""
    reject_root()
    passwords = _passwords()
    try:
        with command_lock():
            _verify_runtime(library)
            for port, method, path, role, expected in (
                (_QUEUE, 'GET', '/', 'owner', 200),
                (_PLAYBACK, 'PROPFIND', '/dav/', 'player', 207),
                (_QUEUE, 'GET', '/', 'player', 401),
                (_PLAYBACK, 'PROPFIND', '/dav/', 'owner', 401),
                (_PLAYBACK, 'GET', '/', 'player', 404),
                (_QUEUE, 'PROPFIND', '/dav/', 'player', 404),
                (_QUEUE, 'GET', '/anime', 'owner', 404),
                (_QUEUE, 'GET', '/anime/', 'owner', 404),
            ):
                _expect(port, method, path, role, passwords[role], expected)
            if library:
                _expect(_LIBRARY, 'GET', '/', 'owner', passwords['owner'], 200)
                _expect(_LIBRARY, 'GET', '/', 'player', passwords['player'], 401)
    except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError, KeyError, subprocess.SubprocessError):
        raise ConfigError('Local login check interrupted. Check ./pi doctor --summary and retry.') from None
