#!/usr/bin/env python3
"""Own explicit private HTTPS listeners without resetting unrelated Tailscale Serve configuration."""
import argparse
from contextlib import nullcontext
import ipaddress
import json
import re
import stat
import sys
from lib.config import ROOT, ConfigError, atomic_write, command_lock, docker, load_env, reject_root, run_compose

CORE_ROUTES = {
    'homer': (443, 'http', '/', False), 'pihole': (8443, 'http', '/admin/', False),
}


class PartialRouteError(ConfigError):
    """A Serve change or its private record could not be confirmed."""


def validate_access(model, env):
    allowed = env.get('ADMIN_BIND_IP', '127.0.0.1')
    try:
        address = ipaddress.ip_address(allowed)
    except ValueError:
        raise ConfigError('ADMIN_BIND_IP must be an explicit IP address.') from None
    rfc1918 = any(address in ipaddress.ip_network(network) for network in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')) if address.version == 4 else False
    if not address.is_loopback and (not rfc1918 or env.get('ACK_LAN_ADMIN') != 'yes'):
        raise ConfigError('LAN administration requires a specific private IP and ACK_LAN_ADMIN=yes; review firewall/client access separately.')
    listeners = set()
    for name, spec in model['services'].items():
        for port in spec.get('ports', []):
            key = (str(port.get('published')), port.get('protocol', 'tcp'))
            if key in listeners:
                raise ConfigError('Duplicate published service port; resolve the conflict before changes.')
            listeners.add(key)
            if port.get('host_ip') not in {'127.0.0.1', '::1', allowed}:
                raise ConfigError('Administrative service has an undeclared or wildcard listener; use the private access policy.')
        if name == 'pihole':
            from service_config import validate_dns_mode
            values = spec.get('environment', {})
            mode = validate_dns_mode(env)
            if values.get('FTLCONF_webserver_port') != '127.0.0.1:8081' or str(values.get('FTLCONF_dns_listeningMode', '')).lower() != mode:
                raise ConfigError('Pi-hole host listeners differ from the reviewed DNS/loopback administration policy.')
    return True


def route_definitions(model, entries=None):
    from modules import catalog
    definitions = dict(CORE_ROUTES)
    if entries is None:
        entries = catalog()
    for meta in entries.values():
        for item in meta['access']:
            if item['service'] in model['services']:
                definitions[item['service']] = (item['https_port'], item['scheme'], item['path'], item['auth'] != 'tailnet')
    return definitions


def desired_routes(model, env):
    from modules import network_owner
    hostname = env.get('TAILNET_HOSTNAME', '').rstrip('.')
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]*\.ts\.net', hostname):
        raise ConfigError('Set TAILNET_HOSTNAME to the actual enrolled node DNS name before planning HTTPS routes.')
    validate_access(model, env)
    routes = []
    ports = set()
    for service, (https_port, scheme, path, enroll) in route_definitions(model).items():
        if service not in model['services']:
            continue
        source_service = network_owner(service, model['services'])
        if service == 'pihole':
            backend = 8081
        else:
            published = model['services'][source_service].get('ports', [])
            if len(published) != 1 or published[0].get('host_ip') != '127.0.0.1' or published[0].get('protocol', 'tcp') != 'tcp':
                raise ConfigError('Serve requires one declared loopback backend; explicit LAN listeners need their own tested HTTPS design.')
            backend = int(published[0]['published'])
        if https_port in ports:
            raise ConfigError('Duplicate private HTTPS port in service metadata.')
        ports.add(https_port)
        routes.append({'service': service, 'port': https_port, 'target': f'{scheme}://127.0.0.1:{backend}',
                       'url': f'https://{hostname}' + (f':{https_port}' if https_port != 443 else '') + path,
                       'hostname': hostname, 'enrollment_required': enroll, 'source_service': source_service})
    return routes


def ts_container():
    result = run_compose('ps', '--quiet', 'tailscale')
    identifiers = result.stdout.split()
    if len(identifiers) != 1 or not re.fullmatch(r'[a-f0-9]{12,64}', identifiers[0]):
        raise ConfigError('Expected one running Tailscale container in this project.')
    return identifiers[0]


def _unique_keys(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ConfigError('Ambiguous duplicate fields in access data.')
    return data


def read_private_json(path, default):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return default
    if not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o600:
        raise ConfigError('Private access state must be a regular mode0600 file.')
    try:
        return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError):
        raise ConfigError('Invalid private access state JSON.') from None


def object_json(text):
    try:
        value = json.loads(text, object_pairs_hook=_unique_keys)
    except (ValueError, TypeError, RecursionError):
        raise ConfigError('Invalid private Tailscale JSON response.') from None
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ConfigError('Unexpected private Tailscale response shape.')
    return value


def normalized_target(target):
    match = isinstance(target, str) and re.fullmatch(r'(?:http|https|https\+insecure)://127\.0\.0\.1:([1-9][0-9]{0,4})/?', target)
    if not match or int(match[1]) > 65535:
        raise ConfigError('Private routes must target an explicit loopback HTTP(S) backend.')
    return target.rstrip('/')


def validate_routes(routes):
    if not isinstance(routes, list):
        raise ConfigError('Invalid private route list.')
    ports, services = set(), set()
    for row in routes:
        if not isinstance(row, dict) or not {'service', 'port', 'target', 'hostname', 'enrollment_required'} <= set(row):
            raise ConfigError('Invalid private route record.')
        if not isinstance(row['service'], str) or not re.fullmatch(r'[a-z][a-z0-9-]*', row['service']) or type(row['port']) is not int or not 1 <= row['port'] <= 65535 or not isinstance(row['hostname'], str) or not re.fullmatch(r'[a-z0-9][a-z0-9.-]*\.ts\.net', row['hostname']) or type(row['enrollment_required']) is not bool:
            raise ConfigError('Invalid private route identity.')
        if row['port'] in ports or row['service'] in services:
            raise ConfigError('Duplicate private route ownership.')
        ports.add(row['port'])
        services.add(row['service'])
        normalized_target(row['target'])
        if 'source_service' in row and (not isinstance(row['source_service'], str) or not re.fullmatch(r'[a-z][a-z0-9-]*', row['source_service'])):
            raise ConfigError('Invalid source service identity.')
    return routes


def owned_routes(path):
    data = read_private_json(path, {'schema_version': 1, 'routes': []})
    if not isinstance(data, dict) or set(data) != {'schema_version', 'routes'} or type(data['schema_version']) is not int or data['schema_version'] != 1:
        raise ConfigError('Invalid private route ownership schema.')
    return validate_routes(data['routes'])


def _validate_listener_maps(config):
    if not isinstance(config, dict):
        raise ConfigError('Invalid Serve status schema.')
    for field in ('Web', 'TCP', 'AllowFunnel'):
        entries = config.get(field, {})
        if not isinstance(entries, dict):
            raise ConfigError('Invalid Serve status schema.')
        pattern = r'([1-9][0-9]{0,4})' if field == 'TCP' else r'[^\s/]+:([1-9][0-9]{0,4})'
        for key, value in entries.items():
            match = isinstance(key, str) and re.fullmatch(pattern, key)
            if not match or int(match[1]) > 65535 or (field == 'AllowFunnel' and type(value) is not bool):
                raise ConfigError('Invalid Serve listener entry.')


def current_proxy(config, hostname, port):
    _validate_listener_maps(config)
    if not isinstance(config.get('Foreground', {}), dict):
        raise ConfigError('Invalid foreground Serve schema.')
    endpoint = f'{hostname}:{port}'
    for foreground in config.get('Foreground', {}).values():
        _validate_listener_maps(foreground)
        if str(port) in foreground.get('TCP', {}) or any(key.endswith(f':{port}') for key in foreground.get('Web', {})) or any(key.endswith(f':{port}') and value for key, value in foreground.get('AllowFunnel', {}).items()):
            raise ConfigError('Requested listener is owned by a foreground Serve session; it was preserved.')
    if any(key != endpoint and key.endswith(f':{port}') for key in config.get('Web', {})):
        raise ConfigError('Requested port has an unrelated hostname handler; it was preserved.')
    web = config.get('Web', {}).get(endpoint, {})
    if not isinstance(web, dict) or not isinstance(web.get('Handlers', {}), dict):
        raise ConfigError('Invalid Serve web-handler schema.')
    handlers = web.get('Handlers', {})
    tcp = config.get('TCP', {}).get(str(port))
    funnel = any(key.endswith(f':{port}') and value for key, value in config.get('AllowFunnel', {}).items())
    if not funnel and str(port) not in config.get('TCP', {}) and endpoint not in config.get('Web', {}):
        return None
    if funnel or not isinstance(tcp, dict) or set(tcp) != {'HTTPS'} or tcp['HTTPS'] is not True:
        raise ConfigError('Requested HTTPS listener has unrelated or public configuration; resolve its ownership manually.')
    if set(handlers) != {'/'}:
        raise ConfigError('Requested listener has unrelated path handlers; no route was changed.')
    handler = handlers['/']
    if not isinstance(handler, dict) or set(handler) != {'Proxy'} or not isinstance(handler['Proxy'], str):
        raise ConfigError('Requested listener has unrelated content or application capabilities; it was preserved.')
    return normalized_target(handler['Proxy'])


def verify_sources(routes):
    """Verify selected running container bindings before publishing private routes."""
    for route in routes:
        service = route.get('source_service', route['service'])
        identifiers = run_compose('ps', '--quiet', service).stdout.split()
        if len(identifiers) != 1 or not re.fullmatch(r'[a-f0-9]{12,64}', identifiers[0]):
            raise ConfigError('Expected one running source container; no routes were changed.')
        template = '{"id":{{json .Id}},"running":{{json .State.Running}},"network":{{json .HostConfig.NetworkMode}},"ports":{{json .NetworkSettings.Ports}}}'
        observed = object_json(docker('inspect', '--format', template, identifiers[0]).stdout)
        if observed.get('running') is not True:
            raise ConfigError('Source container is not running; no routes were changed.')
        if service != route['service']:
            consumers = run_compose('ps', '--quiet', route['service']).stdout.split()
            owner_id = observed.get('id', '')
            if not isinstance(owner_id, str) or not re.fullmatch(r'[a-f0-9]{64}', owner_id) or len(consumers) != 1 or not re.fullmatch(r'[a-f0-9]{12,64}', consumers[0]):
                raise ConfigError('Expected one running namespace consumer and its current source container; no routes were changed.')
            consumer = object_json(docker('inspect', '--format', template, consumers[0]).stdout)
            if consumer.get('running') is not True or consumer.get('network') != 'container:' + owner_id:
                raise ConfigError('Application is not running in its current source container network namespace; recreate the coupled services before publishing routes.')
        if service == 'pihole':
            effective = docker('exec', identifiers[0], 'pihole-FTL', '--config', 'webserver.port').stdout.strip().strip('"')
            if observed.get('network') != 'host' or effective != '127.0.0.1:8081':
                raise ConfigError('Running Pi-hole administration differs from its intended loopback listener.')
        else:
            expected_port = normalized_target(route['target']).rsplit(':', 1)[1]
            bindings = observed.get('ports') or {}
            if not isinstance(bindings, dict):
                raise ConfigError('Invalid running source port bindings.')
            matches = [binding for key, rows in bindings.items() if key.endswith('/tcp') for binding in (rows or [])
                       if isinstance(binding, dict) and binding.get('HostPort') == expected_port]
            if not matches or any(binding.get('HostIp') != '127.0.0.1' for binding in matches):
                raise ConfigError('Running source bindings differ from the intended loopback backend; no routes were changed.')


def enrolled_services():
    enrollment = read_private_json(ROOT / 'local/access-enrollment.json', {'services': []})
    if not isinstance(enrollment, dict) or set(enrollment) != {'services'} or not isinstance(enrollment['services'], list) or any(not isinstance(value, str) for value in enrollment['services']):
        raise ConfigError('Invalid private application-enrollment schema.')
    return set(enrollment['services'])


def _private_routes():
    prior = owned_routes(ROOT / 'local/routes-owned.json')
    return {row['port']: row for row in prior}, enrolled_services()


def _serve_status(container):
    return object_json(docker('exec', container, 'tailscale', 'serve', 'status', '--json').stdout)


def _serve_snapshot():
    container = ts_container()
    state = object_json(docker('exec', container, 'tailscale', 'status', '--json').stdout)
    if state.get('BackendState') != 'Running':
        raise ConfigError('Tailscale enrollment is pending; no routes were changed.')
    if not isinstance(state.get('Self'), dict) or not isinstance(state['Self'].get('DNSName'), str):
        raise ConfigError('Invalid enrolled node identity response.')
    actual_host = state['Self']['DNSName'].rstrip('.')
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]*\.ts\.net', actual_host):
        raise ConfigError('Invalid enrolled node DNS name.')
    return container, actual_host, _serve_status(container)


def _check_route(route, owned, enrolled, config):
    """Check the live listener even when application enrollment is missing."""
    service, port = route['service'], route['port']
    current = current_proxy(config, route['hostname'], port)
    pending = route['enrollment_required'] and service not in enrolled
    if current and pending:
        raise ConfigError('A live listener lacks required application enrollment. Reconcile it privately before applying routes.')
    previous = owned.get(port)
    if previous and (previous['service'] != service or previous['hostname'] != route['hostname']):
        raise ConfigError('Requested port belongs to another recorded service/node; it was preserved.')
    if any(row['service'] == service and row['port'] != port for row in owned.values()):
        raise ConfigError('This service already owns a different port. Review the old listener before changing ports.')
    if current and (not previous or current != normalized_target(previous['target'])):
        raise ConfigError('Serve listener exists outside matching recorded ownership; it was preserved.')
    return pending, current


def check_unpublished(model, env, added):
    """Avoid connecting an existing listener to a newly started backend."""
    if not env.get('TAILNET_HOSTNAME'):
        # A missing local hostname does not mean Serve is empty. No hostname
        # can be trusted here, so reject handlers for ANY node on these ports.
        ports = [spec[0] for service, spec in route_definitions(model).items() if service in added]
        if ports:
            config = _serve_status(ts_container())
            for port in ports:
                current_proxy(config, '', port)
        return
    routes = [route for route in desired_routes(model, env) if route['service'] in added]
    if not routes:
        return
    _, hostname, config = _serve_snapshot()
    for route in routes:
        if route['hostname'] != hostname or current_proxy(config, hostname, route['port']) is not None:
            raise ConfigError('Verify the enrolled node and clear unexpected listeners using docs/access.md before enabling this module.')


def audit_routes(model, env):
    """Compare private ownership with Serve, without requiring every service to be published."""
    from modules import catalog
    review = 'Review private Serve status, route ownership and application enrollment using docs/access.md.'
    try:
        owned, enrolled = _private_routes()
    except (ConfigError, OSError):
        return [('routes', 'FAIL', 'Private route ownership or enrollment data is unreadable or invalid.', review)]
    try:
        _, actual_host, config = _serve_snapshot()
    except (ConfigError, OSError, UnicodeError):
        return [('routes', 'NEEDS_CONFIGURATION', 'Could not verify the enrolled node and private Serve configuration.',
                 'Check Tailscale enrollment and daemon access, then rerun doctor.')]
    hostname = env.get('TAILNET_HOSTNAME', '')
    if not isinstance(hostname, str) or ((hostname or owned) and hostname.rstrip('.') != actual_host):
        return [('routes', 'FAIL', 'Configured private hostname is missing or differs from the enrolled node.', review)]
    try:
        # With no local state, still look for active listeners on managed ports.
        routes = desired_routes(model, {**env, 'TAILNET_HOSTNAME': actual_host})
        validate_routes(routes)
        reserved = [item for entry in catalog().values() for item in entry['access']]
    except (ConfigError, OSError, ValueError, TypeError, KeyError, AttributeError):
        return [('routes', 'NEEDS_CONFIGURATION', 'Cannot determine the intended private HTTPS routes.', review)]
    results = []
    selected = {route['service'] for route in routes}
    if any(row['service'] not in selected for row in owned.values()):
        # Do not expose service identifiers from private files.
        results.append(('stale', 'FAIL', 'Recorded ownership includes a disabled or unknown service.', review))
    # A Serve write can succeed while its ownership write fails. Look even
    # when the module was rolled back and no private record remains.
    active_ports = {route['port'] for route in routes}
    for item in reserved:
        if item['service'] in selected or item['https_port'] in active_ports:
            continue
        try:
            if current_proxy(config, actual_host, item['https_port']) is None:
                continue
        except ConfigError:
            pass  # Conflicting handlers and public listeners need review too.
        results.append((item['service'], 'FAIL', 'A disabled application’s reserved HTTPS port has a listener or conflicting configuration.', review))
    for route in routes:
        service = route['service']
        previous = owned.get(route['port'])
        try:
            _, current = _check_route(route, owned, enrolled, config)
        except ConfigError:
            results.append((service, 'FAIL', 'Serve listener conflicts with private ownership, enrollment or HTTPS policy.', review))
            continue
        if current is None and previous is None:
            results.append((service, 'SKIP', 'No private listener is registered or owned for this service.', ''))
        elif current is None:
            results.append((service, 'FAIL', 'The recorded private listener is missing from Serve.', review))
        elif current != normalized_target(route['target']):
            results.append((service, 'FAIL', 'The owned listener points to a different backend than the selected service.', review))
        else:
            results.append((service, 'PASS', 'Private route registration matches. Login and client access require separate checks.', ''))
    return results


def _save_ownership(rows):
    try:
        atomic_write(ROOT / 'local/routes-owned.json',
                     json.dumps({'schema_version': 1, 'routes': list(rows)}, indent=2) + '\n')
    except OSError:
        raise PartialRouteError('Serve changed but ownership could not be saved. Verify private listeners and records before retrying.') from None


def _set_listener(container, route, *, enable):
    port = f"--https={route['port']}"
    args = ('--bg', port, route['target']) if enable else (port, 'off')
    try:
        docker('exec', container, 'tailscale', 'serve', *args)
        current = current_proxy(_serve_status(container), route['hostname'], route['port'])
    except (ConfigError, OSError, UnicodeError):
        raise PartialRouteError('A Serve change was not confirmed. Inspect private status before retrying.') from None
    if current != (normalized_target(route['target']) if enable else None):
        raise PartialRouteError('Serve change was not confirmed. Check the listener and recorded ownership before retrying.')


def apply_routes(routes, *, created=None):
    validate_routes(routes)
    owned, enrolled = _private_routes()
    container, actual_host, config = _serve_snapshot()
    if any(route['hostname'] != actual_host for route in routes):
        raise ConfigError('Configured TAILNET_HOSTNAME does not match the enrolled node.')
    pending, eligible = [], []
    for route in routes:
        needs_enrollment, _ = _check_route(route, owned, enrolled, config)
        if needs_enrollment:
            pending.append(route['service'])
            continue
        eligible.append(route)
    # Validate every intended mutation and source before the first Serve write.
    verify_sources(eligible)
    for route in eligible:
        # Recheck this listener for a concurrent owner change after preflight.
        latest = _serve_status(container)
        before = current_proxy(config, actual_host, route['port'])
        if current_proxy(latest, actual_host, route['port']) != before:
            raise ConfigError('Serve ownership changed during preflight; no further routes were changed.')
        _set_listener(container, route, enable=True)
        if created is not None and before is None:
            # Keep proof of this exact write even if saving ownership fails.
            created.append(route)
        owned[route['port']] = route
        _save_ownership(owned.values())
    return {'status': 'NEEDS_CONFIGURATION' if pending else 'PASS', 'pending_enrollment': pending,
            'scope': 'route-configuration-only', 'next_action': 'Test allowed and denied clients, application login, and TLS; see docs/access.md.'}


def remove_routes(services, *, removed=None, created=None):
    path = ROOT / 'local/routes-owned.json'
    if not isinstance(services, list) or any(not isinstance(service, str) for service in services):
        raise ConfigError('Removal requires an explicit service list.')
    prior = owned_routes(path)
    selected = [row for row in prior if row['service'] in services]
    if created is not None:
        # Undo only listeners this same command verified creating on empty
        # ports, including a last listener whose ownership write failed.
        validate_routes(created)
        if any(row not in created for row in selected) or any(
                row['port'] == route['port'] and row != route for row in prior for route in created):
            raise ConfigError('Ownership changed during rollback. Review listeners manually.')
        selected = created
    if not selected:
        return {'status': 'PASS', 'scope': 'route-configuration-only'}
    container = ts_container()
    remaining = list(prior)
    config = _serve_status(container)
    initial = {}
    for row in selected:
        current = current_proxy(config, row['hostname'], row['port'])
        initial[row['port']] = current
        if current and current != normalized_target(row['target']):
            raise ConfigError('Recorded Serve route was changed outside this tool; refusing to remove it.')
    for row in selected:
        config = _serve_status(container)
        current = current_proxy(config, row['hostname'], row['port'])
        if current != initial[row['port']]:
            raise ConfigError('Recorded Serve route changed during removal; no further routes were changed.')
        if current:
            _set_listener(container, row, enable=False)
        if removed is not None:
            removed.append((row, current is not None))
        if row in remaining:
            remaining.remove(row)
            _save_ownership(remaining)
    return {'status': 'PASS', 'scope': 'route-configuration-only'}


def undo_module_routes(action, changes):
    """Restore the observed subset, never publish an entire module on rollback."""
    if action == 'enable':
        remove_routes([row['service'] for row in changes], created=changes)
        return
    live = [row for row, present in changes if present]
    missing = [row for row, present in changes if not present]
    if missing:
        # Preserve prior evidence of missing listeners without recreating them.
        owned = owned_routes(ROOT / 'local/routes-owned.json')
        config = _serve_status(ts_container())
        for row in missing:
            if current_proxy(config, row['hostname'], row['port']) is not None:
                raise ConfigError('Serve changed while restoring ownership. Verify the listener manually.')
            if row not in owned:
                owned.append(row)
        _save_ownership(validate_routes(owned))
    if live:
        from service_config import check_docker_versions
        check_docker_versions()
        if apply_routes(live)['status'] != 'PASS':
            raise ConfigError('Application enrollment must be confirmed before restoring access.')


def module_routes(action, module_ids, *, changes=None):
    from modules import catalog
    entries = catalog()
    if action not in {'enable', 'disable'} or not isinstance(module_ids, list) or any(not isinstance(mid, str) or mid not in entries for mid in module_ids):
        raise ConfigError('Unknown module route action or module ID; no routes were changed.')
    services = [service for mid in module_ids for service in entries[mid]['services']]
    if action == 'disable':
        return remove_routes(services, removed=changes)
    env = load_env()
    if not env.get('TAILNET_HOSTNAME'):
        return {'status': 'NEEDS_CONFIGURATION', 'next_action': 'Configure private HTTPS routes after first-run enrollment.'}
    model = json.loads(run_compose('config', '--format', 'json').stdout)
    return apply_routes([r for r in desired_routes(model, env) if r['service'] in services], created=changes)


def enrollable_services(entries=None):
    from modules import catalog
    entries = catalog() if entries is None else entries
    return {item['service'] for meta in entries.values() for item in meta['access'] if item['auth'] != 'tailnet'}


def enroll_services(services, dry_run=False):
    if not isinstance(services, list) or not services or any(not isinstance(s, str) or not s for s in services):
        raise ConfigError('Supply one or more service names to enroll.')
    eligible = enrollable_services()
    if set(services) - eligible:
        raise ConfigError('Only optional services with application authentication use enrollment records.')
    if dry_run:
        return {'schema_version': 1, 'dry_run': True, 'requested': sorted(set(services)),
                'next_action': 'Dry run only; no enrollment state was read or written.'}
    updated = sorted(enrolled_services() | set(services))
    atomic_write(ROOT / 'local/access-enrollment.json', json.dumps({'services': updated}, indent=2) + '\n')
    return {'schema_version': 1, 'enrolled': updated, 'dry_run': False,
            'next_action': 'Run ./pi access apply to publish routes for selected enrolled services.'}


def unenroll_services(services, dry_run=False):
    if not isinstance(services, list) or not services or any(not isinstance(s, str) or not s for s in services):
        raise ConfigError('Supply one or more service names to unenroll.')
    if dry_run:
        return {'schema_version': 1, 'dry_run': True, 'requested': sorted(set(services)),
                'next_action': 'Dry run only; no enrollment state was read or written.'}
    owned = owned_routes(ROOT / 'local/routes-owned.json')
    if any(row['service'] in services for row in owned):
        raise ConfigError('Remove the active private route with ./pi access remove --services NAME before unenrolling.')
    updated = sorted(enrolled_services() - set(services))
    atomic_write(ROOT / 'local/access-enrollment.json', json.dumps({'services': updated}, indent=2) + '\n')
    return {'schema_version': 1, 'enrolled': updated, 'dry_run': False}


def homer_cards(model, env):
    from modules import catalog
    entries = catalog()
    titles = {'homer': 'Home', 'pihole': 'Pi-hole admin'}
    icons = {'home-assistant': 'fas fa-house', 'freshrss': 'fas fa-book', 'webtop': 'fas fa-globe',
             'pihole': 'fas fa-shield-halved', 'uptime-kuma': 'fas fa-heart-pulse',
             'speedtest-tracker': 'fas fa-gauge-high', 'netdata': 'fas fa-chart-line',
             'portainer': 'fas fa-cubes', 'dozzle': 'fas fa-file-lines', 'syncthing': 'fas fa-folder-tree'}
    subtitles = {'home-assistant': 'Open Home Assistant', 'freshrss': 'Pick up a saved story',
                 'webtop': 'Open isolated browser'}
    for meta in entries.values():
        for item in meta['access']:
            titles[item['service']] = item['title']
    household_services = {'home-assistant', 'freshrss', 'webtop'}
    household, owner_only = [], []
    for route in desired_routes(model, env):
        service = route['service']
        if service == 'homer':
            continue
        card = {'service': service, 'name': titles.get(service, service),
                'subtitle': subtitles.get(service, 'Owner bookmark'),
                'icon': icons.get(service, 'fas fa-link'), 'url': route['url']}
        (household if service in household_services else owner_only).append(card)
    lines = ['      - name: Sites won’t open',
             '        subtitle: Save the guide offline · see page 7',
             '        icon: fas fa-book-open',
             '        url: "/assets/home-help.pdf#page=7"']
    for card in household:
        lines.extend([f"      - name: {card['name']}",
                      f"        subtitle: {card['subtitle']}",
                      f"        icon: {card['icon']}",
                      f"        url: {card['url']}"])
    return {'schema_version': 1, 'household_items_yaml': '\n'.join(lines),
            'household': household, 'owner_bookmarks': owner_only}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'apply', 'remove', 'enroll', 'unenroll', 'homer'])
    parser.add_argument('positional_services', nargs='*', help=argparse.SUPPRESS)
    parser.add_argument('--services', nargs='+')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--yaml', action='store_true', help='Print ready-to-paste Homer items YAML for the homer command.')
    args = parser.parse_args(argv)
    requested = list(dict.fromkeys([*(args.positional_services or []), *(args.services or [])]))
    try:
        if args.command in ('enroll', 'unenroll'):
            if not requested:
                parser.error(f'{args.command} requires one or more service names')
            reject_root()
            if args.dry_run:
                result = (enroll_services if args.command == 'enroll' else unenroll_services)(requested, dry_run=True)
            else:
                with command_lock():
                    result = (enroll_services if args.command == 'enroll' else unenroll_services)(requested)
        elif args.command == 'remove':
            if not requested:
                parser.error('remove requires explicit --services')
            reject_root()
            if args.dry_run:
                result = {'schema_version': 1, 'dry_run': True, 'services': requested}
            else:
                with command_lock():
                    result = remove_routes(requested)
        else:
            if args.command == 'apply':
                reject_root()
                if args.dry_run:
                    print(json.dumps({'schema_version': 1, 'dry_run': True, 'services': requested or None,
                                      'next_action': 'Dry run invoked no Docker or Tailscale commands.'}, indent=2))
                    return 0
                from service_config import check_docker_versions
                try:
                    check_docker_versions()
                except ConfigError:
                    print('Cannot publish routes. Verify Docker access and supported Engine and Compose versions in docs/setup.md.', file=sys.stderr)
                    return 1
            # Read the selection under the same lock as the mutation. A plan
            # remains read-only and is never reused as authorization to apply.
            with command_lock() if args.command == 'apply' else nullcontext():
                env = load_env()
                model = json.loads(run_compose('config', '--format', 'json').stdout)
                if args.command == 'homer':
                    result = homer_cards(model, env)
                    if args.yaml:
                        print(result['household_items_yaml'])
                        return 0
                else:
                    routes = desired_routes(model, env)
                    if requested:
                        if set(requested) - {r['service'] for r in routes}:
                            raise ConfigError('Requested route belongs to a disabled or unknown service.')
                        routes = [r for r in routes if r['service'] in requested]
                    if args.command == 'plan':
                        result = {'schema_version': 1, 'routes': routes, 'changes_applied': False}
                    else:
                        result = apply_routes(routes)
        print(json.dumps(result, indent=2))
        return 0
    except (ConfigError, OSError, ValueError, KeyError, TypeError) as exc:
        print(str(exc) if isinstance(exc, ConfigError) else
              'Access operation failed. Check private node name, enrollment, selection and route ownership; unrelated routes were preserved. Inspect private state for partial changes.',
              file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
