"""Walk one owner through first setup. Re-read actual state on every visit."""
import argparse
import getpass
import ipaddress
import os
import shutil
import subprocess
import sys
import warnings

import access
import backup
import configure
import doctor
import modules
import setup
import update
from lib import chat_model, media_check, node_setup
from lib.config import ROOT, ConfigError, append_missing, command_lock, docker, load_env, reject_root
from lib.deployment import has_installation_records
from service_config import check_docker_versions

PROJECT = 'home-pi'
ADMINS = ('pihole', 'uptime-kuma')
BASE = ('homer', *ADMINS)
PHONE_APPS = {'reading': ('freshrss', 'FreshRSS', 18082),
              'home': ('home-assistant', 'Home Assistant', 18123)}
ADMIN_CONFLICT = ('Phone setup requires unpublished Pi-hole and Kuma admin pages. '
                  'Preserve existing routes and review docs/access.md.')
PREVIEW = """Personal setup   /   offline preview
4   Check the Pi. Offer missing packages and Docker on a fresh host.
5   Configure privately, validate and pull. Confirm first startup separately.
6   Sign in to Tailscale. Confirm the Pi name, admin logins and device grants.
    {access_step} Check DNS and confirm your restore drill.
7   Optional Media. Enter VPN details privately and verify both login roles.
8   Pair the projector yourself. Publish only its playback route after review.
9   Test denied devices, VPN failure and playback on your equipment.
10  Optional Library. Verify the owner login and publish its private link.
No settings read, commands run or files changed. Live setup pauses on Enter."""


class Paused(Exception):
    """Owner chose to stop at a safe boundary."""


def confirm(message):
    return input(message + ' [y/N] ').strip().lower() in ('y', 'yes')


def require(message):
    if not confirm(message):
        raise Paused()


def run(*args):
    if args[0] == 'pull':
        print('Downloading the selected images. This can take several minutes.')
    result = subprocess.run([str(ROOT / 'pi'), *args], cwd=ROOT)
    if result.returncode:
        raise ConfigError(f'{args[0]} did not complete. Review the message above before resuming.')


def host(*, from_phone=False, allow_install=True):
    setup.platform_check()
    if not update.clean_commit():
        raise ConfigError('Use a clean, reviewed checkout. Preserve pending edits and follow docs/updates.md.')
    fresh = not (ROOT / '.env').exists()
    if ((ROOT / '.env').is_symlink() or (ROOT / 'local').is_symlink() or
            (fresh and has_installation_records(ROOT)) or doctor.writer_observation()['status'] != 'PASS'):
        raise ConfigError('Check private files and recovery records in docs/recovery.md before setup.')
    if from_phone and any(route['service'] in ADMINS for route in access.owned_routes(ROOT / 'local/routes-owned.json')):
        raise ConfigError(ADMIN_CONFLICT)
    missing = [tool for tool in ('curl', 'openssl', 'ss', 'dig', 'restic', 'shellcheck', 'docker')
               if not shutil.which(tool)]
    if missing:
        if not allow_install:
            raise ConfigError('Check the existing installation and missing packages in docs/setup.md first.')
        if 'docker' in missing:
            if not fresh:
                raise ConfigError('Docker is missing on a configured system. See docs/setup.md before continuing.')
            print('Docker adds a signed APT source, installs Engine and Compose and may start its daemon '
                  'and configure host networking. This is for a blank Pi only.')
        require('Install host packages with sudo, including ' + ', '.join(missing) + '?')
        run('install-deps', *(['--with-docker'] if 'docker' in missing else []))
    if os.environ.get('PI_DOCKER_SUDO') != '1' and docker('version', check=False).returncode:
        require('Docker needs elevated access. Authenticate sudo in this terminal and use it for Docker?')
        subprocess.run(['/usr/bin/sudo', '-v'], check=True, timeout=90)
        os.environ['PI_DOCKER_SUDO'] = '1'
    check_docker_versions()


def setup_password():
    print('Save a new Pi-hole password in your manager. Use 20–64 letters, digits, dots, underscores or dashes.')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        value = getpass.getpass('New Pi-hole password (hidden): ')
        if value != getpass.getpass('Confirm Pi-hole password: '):
            raise ConfigError('Passwords did not match. No configuration written.')
    return value


def standard(*, from_phone=False):
    env = load_env()
    selected = set(modules.selected())
    supported = {'health', 'media', 'anime', 'chat'}
    if from_phone:
        supported.update(PHONE_APPS)
    if (env.get('COMPOSE_PROJECT_NAME') != PROJECT or env.get('TS_AUTHKEY') or 'health' not in selected or
            selected - supported or env.get('ADMIN_BIND_IP', '127.0.0.1') != '127.0.0.1'):
        raise ConfigError('The personal guide expects the standard home-pi installation. '
                          'Leave other selections intact and use docs/setup.md.')
    return env, selected


def installed():
    return sorted(docker('ps', '--all', '--filter', f'label=com.docker.compose.project={PROJECT}',
                         '--format', '{{.Label "com.docker.compose.service"}}').stdout.splitlines())


def verified(*, from_phone=False, require_home=False):
    """Check deployment markers against the selected images, running containers and mounts."""
    env, _ = standard(from_phone=from_phone)
    model = update.selected_model()
    names = sorted(model['services'])
    records = backup.inventory(model, names, PROJECT, backup.state_policy())
    state, revisions = update.prior_revisions(records, project=PROJECT)
    if (not records or installed() != names or sorted(state['services']) != names or sorted(revisions) != names
            or state.get('pending') or set(revisions.values()) != {update.clean_commit()}
            or any(not r['was_running'] or r['image_reference'] != model['services'][r['service']]['image']
                   for r in records)):
        raise ConfigError('Installation is stopped, incomplete or on a different build. '
                          'Use docs/setup.md to recover it. Do not repeat first startup.')
    checks = doctor.collect(env, model, names)
    # Only these unfinished first-run settings can be completed by the next steps.
    pending = set() if require_home else {'tailscale.enrollment', 'dns.configuration', 'dns.blocking'}
    if not doctor.successful([r for r in checks if r['id'] not in pending or r['status'] != 'NEEDS_CONFIGURATION']):
        for row in checks:
            if row['status'] == 'FAIL' or (row['status'] == 'NEEDS_CONFIGURATION' and row['id'] not in pending):
                print(f"  {row['id']}   {row['next_action']}")
        raise ConfigError('Resolve the failed runtime checks first. Leave running services in place.')
    if require_home and pending_routes(model, ['homer'], from_phone=True):
        raise ConfigError('Complete Home access with ./pi guide --from-phone before adding an app.')
    return model


def start(*, from_phone=False):
    if not (ROOT / '.env').exists():
        selection_path = ROOT / 'local/selection.json'
        if (has_installation_records(ROOT) or installed() or selection_path.is_symlink()
                or (selection_path.exists() and set(modules.selected()) != {'health'})):
            raise ConfigError('Existing installation or selection found. See docs/setup.md before configuring.')
        require('Create private settings for Home, Pi-hole, Tailscale and Uptime Kuma?')
        configure.configure(PROJECT, new_password=setup_password())
    _, selection = standard(from_phone=from_phone)
    if not has_installation_records(ROOT):
        if selection != {'health'} or installed():
            raise ConfigError('Found an existing or nonstandard installation. See docs/setup.md before startup.')
        require('Review docs/image-review.md. Validate and download the four pinned service images?')
        run('validate')
        run('pull')
        require('Have a backup destination and second way in? Start the four services on this fresh Pi?')
        # Startup also runs doctor, which returns 1 when enrollment is pending.
        # Never retry it. Prove what actually started before allowing sign-in.
        print('Starting Home Pi and checking readiness. Keep this window open.')
        result = subprocess.run([str(ROOT / 'pi'), 'start'], cwd=ROOT, capture_output=True, text=True)
        if result.returncode not in (0, 1) or not has_installation_records(ROOT):
            # Show the normal CLI's sanitized preflight guidance, never raw logs.
            for line in (result.stderr or '').splitlines():
                if line.startswith('Setup failed: '):
                    print(line, file=sys.stderr)
            raise ConfigError('Startup was interrupted or incomplete. See docs/setup.md for recovery.')
    with command_lock():
        model = verified(from_phone=from_phone)
    print('Verified the running services against the installed build.')
    return model


def pending_routes(model, services, *, from_phone=False):
    env = load_env()
    reports = access.audit_routes(model, env)
    states = {name: status for name, status, _, _ in reports}
    if any(status not in ('PASS', 'SKIP') for _, status, _, _ in reports) or not set(services) <= states.keys():
        raise ConfigError('Private routes could not be verified. Check ./pi doctor --summary and docs/access.md.')
    if from_phone and (set(services).intersection(ADMINS) or any(states.get(s) != 'SKIP' for s in ADMINS)):
        raise ConfigError(ADMIN_CONFLICT)
    return [name for name in services if states[name] == 'SKIP']


def publish(model, services, policy, *, from_phone=False, app_route=None, gateway=None):
    missing = pending_routes(model, services, from_phone=from_phone)
    if not missing:
        return
    routes = [row for row in access.desired_routes(model, load_env()) if row['service'] in missing]
    if {r['service'] for r in routes} != set(missing) or (app_route and routes != [app_route]):
        raise ConfigError('Missing route definition. No links published.')
    print('In Tailscale, back up your policy and run the device tests. Remove overlapping broad grants.')
    print(policy)
    for row in routes:
        print(f"  {row['service']}   {row['target']} → private HTTPS port {row['port']}")
    gated = [r['service'] for r in routes if r['enrollment_required']]
    if gated:
        require('Device tests passed and app logins verified? Record enrollment and publish only these links?')
    else:
        require('Device policy tests passed and app logins verified? Publish only the listed links?')
    with command_lock():
        live = verified(from_phone=from_phone, require_home=from_phone and 'homer' not in services)
        current = [r for r in access.desired_routes(live, load_env()) if r['service'] in missing]
        if current != routes or pending_routes(live, services, from_phone=from_phone) != missing:
            raise ConfigError('Route plan changed. Review again before publishing.')
        if gateway and home_gateway() != gateway:
            raise ConfigError('Home Assistant gateway changed. Review proxy trust before publishing.')
        if gated:
            access.enroll_services(gated)
        if (access.apply_routes(routes, model=live)['status'] != 'PASS'
                or pending_routes(live, services, from_phone=from_phone)):
            raise ConfigError('Some private links remain unverified. Check ./pi doctor --summary.')


def dns():
    env = load_env()
    if doctor.successful(doctor.dns_observations(env)):
        return
    if any(k in env for k in ('DNS_PROBE_SERVER', 'DNS_BLOCK_TEST_NAME', 'DNS_BLOCK_TEST_ADDRESS')):
        raise ConfigError('Existing DNS probe settings were preserved. See docs/diagnostics.md.')
    print('In Pi-hole, block a harmless name you control for this Pi. Leave household DNS unchanged.')
    require('Test Pi-hole on loopback and save these diagnostic settings if both transports pass?')
    blocked = input('Blocked test hostname: ').strip().lower()
    answer = input('Blocking reply [0.0.0.0, NXDOMAIN or NODATA]: ').strip().upper() or '0.0.0.0'
    if (not doctor.NAME_RE.fullmatch(blocked)
            or blocked.rstrip('.') == env.get('DNS_PROBE_NAME', 'example.com').lower().rstrip('.')):
        raise ConfigError('Choose a valid blocked test name different from the allowed name.')
    if answer not in ('NXDOMAIN', 'NODATA'):
        try:
            answer = str(ipaddress.IPv4Address(answer))
        except ValueError:
            raise ConfigError('Enter the expected IPv4 blocking address, NXDOMAIN or NODATA.') from None
    settings = dict(DNS_PROBE_SERVER='127.0.0.1', DNS_BLOCK_TEST_NAME=blocked, DNS_BLOCK_TEST_ADDRESS=answer)
    if not doctor.successful(doctor.dns_observations({**env, **settings})):
        raise ConfigError('The UDP/TCP probes did not pass. Check the test client and Pi-hole blocking mode.')
    with command_lock():
        append_missing(env, settings)


def phone_home(model):
    print('\n6   Private access from your phone')
    print('Use your personal Tailscale account with MFA. Enable MagicDNS and HTTPS.')
    node_setup.ensure_node(confirm)
    missing = pending_routes(model, ['homer'], from_phone=True)
    print('Use config/tailscale-phone-policy.example.json as the final example. '
          'Use your own Tailscale addresses. Add grants and tests one service at a time. '
          'Tag only this Pi. Keep 8443 and 8444 blocked for every device.')
    if missing or not doctor.successful(doctor.dns_observations(load_env())):
        print('In your phone SSH app, add two temporary local forwards over LAN SSH. '
              'Bind only to 127.0.0.1. Stop if the app cannot do this.\n'
              '  Phone 127.0.0.1:13001 → Pi 127.0.0.1:3001\n'
              '  Phone 127.0.0.1:18081 → Pi 127.0.0.1:8081\n'
              'Open http://127.0.0.1:13001/ to set up or verify your Kuma admin login.\n'
              'Open http://127.0.0.1:18081/admin/ to test Pi-hole.')
        require('Verified both logins through the temporary forwards?')
        dns()
        require('Signed out of both pages, closed the two forwards and verified the local links no longer open?')
    if missing:
        publish(model, ['homer'], 'Allow only this phone to reach Home on TCP 443. '
                'Leave projector, queue and Library access off.', from_phone=True)
    print(access.bookmarks(model, load_env()))
    print('Test Home on the phone with Tailscale. Verify direct LAN and private HTTPS admin links fail. '
          'Keep SSH access on the home LAN.')


def home(model, from_mac):
    print('\n6   Private access')
    print('Sign in to Tailscale on your Mac and phone. Enable MagicDNS and HTTPS.')
    node_setup.ensure_node(confirm)
    if pending_routes(model, BASE):
        print('Keep the projector signed out until step 8.')
        print('Adapt config/tailscale-personal-policy.example.json using your Tailscale addresses.')
        if not from_mac:
            print('Use the Mac SSH tunnel described in docs/access.md for the two local pages.')
        print('Mac only   http://127.0.0.1:13001/        Create your Kuma admin login.\n'
              '           http://127.0.0.1:18081/admin/ Test your Pi-hole password.')
        publish(model, BASE, 'Allow Home on Mac and phone. Keep 8443 and 8444 Mac-only. '
                'Reserve 8453 for Mac and phone. Leave 8455 and projector access off.')
    print(access.bookmarks(model, load_env()))
    dns()


def add_module(name, prompt, *, from_phone=False):
    require(prompt)
    if name == 'media' and not any(k.startswith('MEDIA_') for k in load_env()):
        print('Create a separate Mullvad WireGuard device for Media. Have its key and IPv4 /32 ready.')
        subprocess.run([sys.executable, '-B', str(ROOT / 'modules/media/setup.py')], cwd=ROOT, check=True)
    planned = modules.plan(enable=name)
    added = planned['service_changes']['enable']
    if (not added or planned['service_changes']['disable'] or set(added) & access.enrolled_services()
            or (name in PHONE_APPS and added != [PHONE_APPS[name][0]])
            or (name == 'chat' and added != ['private-chat'])):
        raise ConfigError('Review selection and old enrollment before enabling this module.')
    print('New services only   ' + ', '.join(added))
    require('Pull these pinned images and enable this module?')
    run('pull', name)
    print('Starting the new services and checking readiness.')
    if from_phone:
        # The image pull can take minutes. Check the running core again before enablement.
        with command_lock():
            model = verified(from_phone=True, require_home=True)
            if name == 'chat':
                check_library(model)
    modules.change(enable=name, require_unenrolled=True)
    with command_lock():
        return verified(from_phone=from_phone, require_home=from_phone)


def media(model, *, from_phone=False):
    owners = 'this phone' if from_phone else 'the Mac and phone'
    print('\n7   Optional Media')
    if 'media' not in modules.selected():
        add = 'Have you tested phone access, denied devices and restored an off-Pi backup? Add Media?'
        model = add_module('media', add, from_phone=from_phone)
    if pending_routes(model, ['media-gateway', 'torrserver'], from_phone=from_phone):
        print('Check owner and player passwords locally. Only enter them at the hidden prompts.')
        media_check.verify_logins()
        print('Queue and playback login checks passed.')
    if pending_routes(model, ['media-gateway'], from_phone=from_phone):
        publish(model, ['media-gateway'], f'8453 only for {owners}. Deny the projector.', from_phone=from_phone)
    print(access.bookmarks(model, load_env()))
    if pending_routes(model, ['torrserver'], from_phone=from_phone):
        print('\n8   On the projector, pair Tailscale with your phone. Leave exit nodes off.')
        publish(model, ['torrserver'], 'Add the projector address. Allow only TCP 8454 to the Pi.',
                from_phone=from_phone)
        print(access.bookmarks(model, load_env()))
    if 'anime' not in modules.selected():
        print('\n9   Stop before using the queue. Follow the isolated tunnel-loss and denied-device '
              'checks in modules/media/README.md. Then test one permitted file in Kodi.')
        print('\n10  Optional Library')
        model = add_module('anime', 'Have those checks and playback passed? Add Library for Watch, Read and Home?',
                           from_phone=from_phone)
    if pending_routes(model, ['anime-gateway'], from_phone=from_phone):
        media_check.verify_logins(library=True)
        print('Library accepted owner and denied player.')
        publish(model, ['anime-gateway'], f'Add 8455 for {owners} only. Keep the projector on 8454 alone.',
                from_phone=from_phone)
    print(access.bookmarks(model, load_env()))
    print('Pin Library on your phone for Watch, Read and Home. On the projector open Kodi → Favourites → Home Pi.')


def home_gateway():
    """Show only the observed Home Assistant bridge peer for manual proxy setup."""
    result = docker('network', 'inspect', '--format', '{{(index .IPAM.Config 0).Gateway}}',
                    PROJECT + '_home', timeout=10)
    try:
        peer = ipaddress.IPv4Address(result.stdout.strip())
    except ValueError:
        peer = None
    if peer is None or not any(peer in ipaddress.ip_network(net) for net in
                               ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
        raise ConfigError('Cannot verify a private Home Assistant bridge gateway. Review modules/home/README.md.')
    return str(peer)


def check_library(model):
    if ('anime' not in modules.selected() or
            pending_routes(model, ['anime-gateway'], from_phone=True)):
        raise ConfigError('Finish owner Library setup and verify private port 8455 before adding Chat.')


def phone_chat():
    with command_lock():
        check_library(verified(from_phone=True, require_home=True))
    if 'chat' not in modules.selected():
        print('Chat shares the Library login. Every device with owner access to 8455 can use it. '
              'Test denied devices and the player login before continuing.')
        require('Only your trusted personal devices can reach Library and you have tested a restore?')
        require('Download or verify the 491 MB Qwen2.5 0.5B model directly from Hugging Face on this Pi?')
        chat_model.prepare(ROOT)
        add_module('chat', 'Model verified. Review the private Chat service for activation?', from_phone=True)
    print('Reload Library on your phone and tap Chat. Closing Chat clears the conversation. No new port.')


def phone_app(name):
    """Add one named app to an established installation without starting the media flow."""
    service, title, local_port = PHONE_APPS[name]
    with command_lock():
        model = verified(from_phone=True, require_home=True)
    if name not in modules.selected():
        # Create new private state directories at 0700. Leave existing ownership and modes alone.
        previous = os.umask(0o077)
        try:
            model = add_module(name, f'Checked device denials, capacity and an off-Pi restore? Add {title}?',
                               from_phone=True)
        finally:
            os.umask(previous)
    if pending_routes(model, [service], from_phone=True):
        route = next((r for r in access.desired_routes(model, load_env()) if r['service'] == service), None)
        if not route or not route['enrollment_required'] or not route['target'].startswith('http://'):
            raise ConfigError('Expected an enrollment-gated loopback HTTP app. No route published.')
        backend = access.normalized_target(route['target']).removeprefix('http://')
        print(f'In your phone SSH app, bind a temporary local forward only to loopback.\n'
              f'  Phone 127.0.0.1:{local_port} → Pi {backend}\n'
              f'Open http://127.0.0.1:{local_port}/ and create or verify your {title} login.\n'
              'If the wizard appears unexpectedly, pause and check existing state.')
        gateway = None
        if name == 'reading':
            print('Use SQLite and form authentication. Disable anonymous access and APIs. '
                  'Remove unwanted starter feeds and check archiving.\n'
                  f'Use this base URL for private HTTPS once enrolled   {route["url"]}')
        else:
            gateway = home_gateway()
            print('Use modules/home/README.md to review the http section in home-assistant/config/configuration.yaml.\n'
                  'Set use_x_forwarded_for to true. Under trusted_proxies allow only this bridge peer   ' + gateway +
                  '\nIf edited, restart Home Assistant alone and verify the local login again.')
            require('Verified proxy trust for this exact peer and confirmed the running configuration?')
        require('Verified your login and checked a signed-out browser cannot read private data?')
        require('Signed out, closed this forward and checked the local link no longer opens?')
        publish(model, [service], f'Allow only the owner phone on TCP {route["port"]}. Deny every other device '
                'on this port. Keep 8443 and 8444 closed.', from_phone=True, app_route=route, gateway=gateway)
    print(access.bookmarks(model, load_env()))
    print(f'Test {title} over private HTTPS on your phone. Check the projector and another device are denied. '
          f'Follow modules/{name}/README.md for backup, restore and live checks.')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='pi guide', description=__doc__, allow_abbrev=False)
    device = parser.add_mutually_exclusive_group()
    device.add_argument('--from-mac', action='store_true', help='Use the two admin tunnels provided by the Mac launcher.')
    device.add_argument('--from-phone', action='store_true',
                        help='Use phone LAN SSH with temporary local forwards. Leave admin pages unpublished.')
    parser.add_argument('--add', choices=[*PHONE_APPS, 'chat'], action='append', help='Add or resume one app after phone setup.')
    parser.add_argument('--dry-run', action='store_true', help='Show the steps offline.')
    options = parser.parse_args(argv)
    if options.add:
        if not options.from_phone or len(options.add) != 1:
            parser.error('Use --from-phone and one --add option at a time.')
        options.add = options.add[0]
    if options.dry_run:
        if options.add == 'chat':
            print('Offline preview   Private Chat\nVerify owner Library, confirm model download, '
                  'then review and enable one isolated service. No new route. No files or network used.')
            return 0
        if options.add:
            print(f'Offline preview   {PHONE_APPS[options.add][1]}\n'
                  'Verify the installed core and private Home route. Offer only the requested app.\n'
                  'Use a temporary phone SSH forward. Confirm login, close the forward and review device grants.\n'
                  'Publish only this app after confirmation. No settings read, commands run or files changed.')
            return 0
        print(PREVIEW.format(access_step='Use phone SSH forwards. Publish only Home.' if options.from_phone
                             else 'Review Home and admin routes.'))
        return 0
    try:
        reject_root()
        if not all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)):
            raise ConfigError('Open a private interactive terminal to use guided setup.')
        if options.add and (not (ROOT / '.env').exists() or not has_installation_records(ROOT)):
            raise ConfigError('Finish core setup with ./pi guide --from-phone before adding an app.')
        print('Press Return at a yes/no question to pause. Reopen the guide to check the Pi and resume.')
        print('\n4   Pi requirements')
        host(from_phone=options.from_phone, allow_install=not options.add)
        if options.add == 'chat':
            phone_chat()
            return 0
        if options.add:
            phone_app(options.add)
            return 0
        print('\n5   Home Pi services')
        model = start(from_phone=options.from_phone)
        if options.from_phone:
            phone_home(model)
        else:
            home(model, options.from_mac)
        media(model, from_phone=options.from_phone)
        return 0
    except (Paused, EOFError, KeyboardInterrupt):
        extra = f' --add {options.add}' if options.add else ''
        flags = f' --from-phone{extra}' if options.from_phone else ''
        resume = 'Reopen the launcher' if options.from_mac else f'From the Pi checkout, run ./pi guide{flags} again'
        print(f'\nPaused. {resume} to check current progress. Do not repeat a manual start.')
        return 0
    except ConfigError as exc:
        print('Setup stopped. ' + str(exc), file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, getpass.GetPassWarning):
        print('Setup interrupted. Check the last step and private settings before resuming.', file=sys.stderr)
    finally:
        if options.from_phone:
            print('Sign out of any open admin pages and close temporary forwards in your phone SSH app.')
    return 1
