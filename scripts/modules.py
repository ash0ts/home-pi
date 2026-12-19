#!/usr/bin/env python3
"""Small module catalog and explicit desired-state changes for home-pi."""

import argparse
import errno
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import socket
import subprocess
import sys

sys.dont_write_bytecode = True
import releases
from lib.config import (ConfigError, ROOT, atomic_write, command_lock, compose_args, docker, load_env,
                        parse_compose_model, reject_root, run_compose)

CORE = ["pihole", "tailscale", "homer"]
ID = re.compile(r"^[a-z][a-z0-9-]{0,47}$")
SECRET = re.compile(r"^[A-Z][A-Z0-9_]*$")
FIELDS = {"schema_version", "id", "description", "services", "requires", "access", "state", "secrets"}
ACCESS_FIELDS = {"service", "title", "https_port", "scheme", "path", "auth"}
STATE_FIELDS = {"service", "target", "kind", "consistency", "reason"}
SYSTEM_BINDS = {("/var/run/docker.sock", "/var/run/docker.sock"), ("/dev/net/tun", "/dev/net/tun")}


def _unique_strings(values, name, pattern=None):
    if not isinstance(values, list) or any(not isinstance(value, str) or not value or (pattern and not pattern.fullmatch(value)) for value in values):
        raise ConfigError(f"Module {name} must be an array of valid strings.")
    if len(values) != len(set(values)):
        raise ConfigError(f"Module {name} contains duplicates.")


def _metadata(data, module_id):
    if not isinstance(data, dict) or set(data) != FIELDS or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ConfigError(f"Module {module_id} requires schema_version 1 and the exact supported metadata fields; hooks are not allowed.")
    if data["id"] != module_id or not isinstance(data["description"], str) or not data["description"].strip():
        raise ConfigError(f"Module {module_id} has an invalid ID or description.")
    for name in ("services", "requires", "secrets"):
        _unique_strings(data[name], name, SECRET if name == "secrets" else ID)
    if not data["services"]:
        raise ConfigError(f"Module {module_id} must own at least one service.")
    if not isinstance(data["access"], list) or not isinstance(data["state"], list):
        raise ConfigError(f"Module {module_id} access and state must be arrays.")
    seen_access, seen_state = set(), set()
    for access in data["access"]:
        if not isinstance(access, dict) or set(access) != ACCESS_FIELDS or access.get("service") not in data["services"]:
            raise ConfigError(f"Module {module_id} has invalid access metadata.")
        if any(not isinstance(access[key], str) or not access[key] for key in ("title", "scheme", "path", "auth")):
            raise ConfigError(f"Module {module_id} has incomplete access metadata.")
        if access["scheme"] not in ("http", "https", "https+insecure") or not access["path"].startswith("/") or type(access["https_port"]) is not int or not 1 <= access["https_port"] <= 65535:
            raise ConfigError(f"Module {module_id} has invalid access path, scheme, or HTTPS port.")
        if access["service"] in seen_access:
            raise ConfigError(f"Module {module_id} declares multiple routes for one service.")
        seen_access.add(access["service"])
    for state in data["state"]:
        if not isinstance(state, dict) or not {"service", "target", "kind", "consistency"} <= set(state) or set(state) - STATE_FIELDS or state.get("service") not in data["services"]:
            raise ConfigError(f"Module {module_id} has invalid state metadata.")
        if not isinstance(state["target"], str) or not state["target"].startswith("/") or ".." in Path(state["target"]).parts or state["kind"] not in ("essential", "history", "cache") or state["consistency"] != "stop":
            raise ConfigError(f"Module {module_id} state requires an absolute target, known kind, and stop consistency.")
        if "reason" in state and (not isinstance(state["reason"], str) or not state["reason"].strip()):
            raise ConfigError(f"Module {module_id} state reason must be text.")
        identity = (state["service"], state["target"])
        if identity in seen_state:
            raise ConfigError(f"Module {module_id} declares a state target twice.")
        seen_state.add(identity)
    return data


def catalog():
    directory = ROOT / "modules"
    if directory.is_symlink():
        raise ConfigError("The modules directory must not be a symbolic link.")
    if not directory.exists():
        return {}
    result = {}
    for path in sorted(directory.iterdir()):
        if path.name.startswith(("_", ".")):
            continue
        if not ID.fullmatch(path.name) or path.is_symlink() or not path.is_dir():
            raise ConfigError("Module paths must be ordinary directories with valid IDs; symbolic links are refused.")
        for filename in ("module.json", "compose.yaml"):
            file = path / filename
            if file.is_symlink() or not file.is_file():
                raise ConfigError(f"Module {path.name} requires regular module.json and compose.yaml files.")
        try:
            result[path.name] = _metadata(json.loads((path / "module.json").read_text()), path.name)
        except (ValueError, UnicodeError) as exc:
            raise ConfigError(f"Module {path.name} has invalid JSON metadata.") from exc
    ownership = set(CORE)
    for entry in result.values():
        if ownership.intersection(entry["services"]):
            raise ConfigError("Duplicate service ownership across modules/core.")
        ownership.update(entry["services"])
    return result


def resolve(selection, entries=None):
    entries = catalog() if entries is None else entries
    _unique_strings(selection, "selection", ID)
    ordered, visiting, visited = [], set(), set()
    def visit(name):
        if name not in entries:
            raise ConfigError(f"Unknown module or missing dependency: {name}. Check ./pi modules --catalog for available IDs.")
        if name in visiting:
            raise ConfigError("Module dependency cycle detected.")
        if name in visited:
            return
        visiting.add(name)
        for dependency in sorted(entries[name]["requires"]):
            visit(dependency)
        visiting.remove(name)
        visited.add(name)
        ordered.append(name)
    for name in sorted(selection):
        visit(name)
    return ordered


def selected():
    path = ROOT / "local" / "selection.json"
    if path.is_symlink() or not path.is_file():
        raise ConfigError("Desired selection missing. Browse with ./pi modules --catalog. Run ./pi init --preset standard for a new install or ./pi init --existing for migration.")
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict) or set(data) != {"schema_version", "modules"} or type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise ValueError()
        return resolve(data["modules"])
    except (ValueError, TypeError, KeyError) as exc:
        raise ConfigError("Invalid local/selection.json; expected schema_version 1 and a modules array.") from exc


def compose_files(selection=None):
    ordered = selected() if selection is None else resolve(selection)
    return [ROOT / "docker-compose.yaml", *[ROOT / "modules" / name / "compose.yaml" for name in ordered]]


def metadata_for_services(selection=None):
    entries = catalog()
    ordered = selected() if selection is None else resolve(selection, entries)
    result = {}
    for name in ordered:
        entry = entries[name]
        for service in entry["services"]:
            if service in result or service in CORE:
                raise ConfigError("Duplicate service ownership across modules/core.")
            result[service] = {"module": name, "access": [row for row in entry["access"] if row["service"] == service],
                               "state": [row for row in entry["state"] if row["service"] == service], "secrets": entry["secrets"]}
    return result


def _model(files, consistency=True):
    args = ["config", "--format", "json"]
    if not consistency:
        args.extend(["--no-consistency", "--no-env-resolution"])
    try:
        return parse_compose_model(run_compose(*args, files=files).stdout)
    except ValueError as exc:
        raise ConfigError("Compose returned an invalid model; private output was suppressed.") from exc


def _listener_host(host, env):
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.is_loopback:
        return True
    rfc1918 = (ipaddress.ip_network("10.0.0.0/8"), ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("192.168.0.0/16"))
    return (address.version == 4 and any(address in network for network in rfc1918)
            and env.get("ADMIN_BIND_IP") == host and env.get("ACK_LAN_ADMIN") == "yes")


def network_owner(service, services):
    """Follow a shared network namespace to the service that publishes its ports."""
    visited = set()
    while services[service].get("network_mode", "").startswith("service:"):
        if service in visited:
            raise ConfigError("Service network namespace cycle detected.")
        visited.add(service)
        service = services[service]["network_mode"].split(":", 1)[1]
        if service not in services:
            raise ConfigError("Service network namespace refers to a missing service.")
    return service


SERVE_TARGET = "io.home-pi.serve-target"


def route_backend(service, services):
    """Resolve one published TCP port without relying on Compose list order."""
    owner = network_owner(service, services)
    ports = services[owner].get("ports", [])
    target = services[service].get("labels", {}).get(SERVE_TARGET)
    if target is None and len(ports) == 1 and ports[0].get("protocol", "tcp") == "tcp":
        return ports[0]
    # In a shared namespace each listener must correspond to exactly one
    # consumer. The label references a Compose port target via a YAML anchor.
    targets = [str(port.get("target")) for port in ports]
    selectors = [str(spec["labels"][SERVE_TARGET]) for name, spec in services.items()
                 if SERVE_TARGET in spec.get("labels", {}) and network_owner(name, services) == owner]
    if (target is None or str(target) not in targets or len(set(targets)) != len(ports)
            or sorted(selectors) != sorted(targets)
            or any(port.get("protocol", "tcp") != "tcp" or port.get("host_ip") != "127.0.0.1"
                   for port in ports)):
        raise ConfigError(f"Service {service} requires one unambiguous TCP backend per private route.")
    return ports[targets.index(str(target))]


def validate_storage(model):
    marker = ROOT / "local" / "storage.json"
    if marker.is_symlink():
        raise ConfigError("Storage marker must not be a symbolic link.")
    mounts = []
    try:
        if marker.exists():
            data = json.loads(marker.read_text())
            if not isinstance(data, dict) or set(data) != {"mounts"} or not isinstance(data["mounts"], list):
                raise ValueError()
            mounts = data["mounts"]
        for mount in mounts:
            if not isinstance(mount, dict) or set(mount) - {"path", "device"} or not isinstance(mount.get("path"), str):
                raise ValueError()
            path = Path(mount["path"])
            if not path.is_absolute() or ".." in path.parts or ("device" in mount and type(mount["device"]) is not int):
                raise ValueError()
        root = ROOT.resolve()
        for spec in model.get("services", {}).values():
            for bind in spec.get("volumes", []):
                if bind.get("type") != "bind" or bind.get("read_only") or (bind.get("source"), bind.get("target")) in SYSTEM_BINDS:
                    continue
                source = Path(bind.get("source", ""))
                if not source.is_absolute():
                    raise ConfigError("Rendered state bind sources must be absolute paths.")
                resolved = source.resolve()
                outside = not resolved.is_relative_to(root)
                covering = [mount for mount in mounts if resolved.is_relative_to(Path(mount["path"]).resolve())]
                if outside and not resolved.exists():
                    raise ConfigError("An external state bind source is absent. Provision the verified mounted data directory explicitly before enabling this module.")
                if outside and not covering:
                    raise ConfigError("External state requires a covering expected filesystem in local/storage.json; directory existence alone does not prove mounted storage.")
                if not covering:
                    # New state directories inside the checkout may be created by
                    # prepare_bind_directories. Symlink escapes were resolved above.
                    continue
                expected = max(covering, key=lambda row: len(Path(row["path"]).resolve().parts))
                mountpoint = Path(expected["path"])
                if mountpoint.is_symlink() or not os.path.ismount(mountpoint):
                    raise ConfigError("An expected data filesystem is not mounted. No directories were created; remount and verify storage before retrying.")
                device = mountpoint.stat().st_dev
                if "device" in expected and device != expected["device"]:
                    raise ConfigError("An expected data filesystem has a different device identity; verify storage before retrying.")
                existing = resolved
                while not existing.exists() and existing != existing.parent:
                    existing = existing.parent
                if existing.stat().st_dev != device:
                    raise ConfigError("State resolves to a different filesystem than its expected mount; verify nested mounts and symlinks before retrying.")
    except (ValueError, KeyError, TypeError) as exc:
        raise ConfigError("Invalid local/storage.json; expected mounts with absolute path and optional integer device ID.") from exc


def validate(selection, probe_services=(), *, env_override=None, model_loader=None, runtime_checks=True):
    """Check real module semantics with optional isolated static inputs.

    CI supplies dummy environment values and a Compose loader using only its
    temporary env file. Runtime callers retain the private-config/storage checks.
    """
    entries = catalog()
    ordered = resolve(selection, entries)
    metadata = metadata_for_services(ordered)
    env = load_env() if env_override is None else dict(env_override)
    render = _model if model_loader is None else model_loader
    for name in ordered:
        if any(not env.get(key) for key in entries[name]["secrets"]):
            raise ConfigError(f"Module {name} is missing required private settings. Follow modules/{name}/README.md. No values were printed.")
    owners = {}
    for name, files in [("core", [ROOT / "docker-compose.yaml"]), *[(name, [ROOT / "modules" / name / "compose.yaml"]) for name in ordered]]:
        fragment = render(files, consistency=False).get("services", {})
        services = set(fragment)
        if any(spec.get("env_file") for spec in fragment.values()):
            raise ConfigError("Module service env_file is unsupported; use declared private root .env settings.")
        if name != "core" and services != set(entries[name]["services"]):
            raise ConfigError(f"Module {name} service ownership differs between Compose and metadata.")
        for service in services:
            if service in owners:
                raise ConfigError("Duplicate service ownership across Compose fragments; silent merges are refused.")
            owners[service] = name
    model = render(compose_files(ordered))
    services = model.get("services", {})
    if 'pihole' in services:
        from service_config import validate_dns_mode
        mode = validate_dns_mode(env)
        declared = str(services['pihole'].get('environment', {}).get('FTLCONF_dns_listeningMode', 'local')).lower()
        if declared != mode:
            raise ConfigError('Pi-hole DNS listening mode differs from the reviewed private setting.')
    if set(services) != set(owners):
        raise ConfigError("The merged service set differs from declared ownership.")
    listeners, routes = {}, {443: "homer", 8443: "pihole"}
    backends = set()
    for service, spec in services.items():
        if service in metadata and spec.get("network_mode") == "host":
            raise ConfigError("Optional modules must use isolated Docker networks, not host networking.")
        if service in metadata and spec.get("privileged"):
            raise ConfigError("Privileged optional containers are unsupported; pass only the explicitly required capabilities or devices.")
        for port in spec.get("ports", []):
            if "published" not in port:
                raise ConfigError("Randomly assigned backend ports are unsupported; publish a fixed loopback listener.")
            try:
                published = int(port["published"])
            except (TypeError, ValueError) as exc:
                raise ConfigError("Port ranges are unsupported; use explicit published ports.") from exc
            host = port.get("host_ip")
            if not isinstance(host, str):
                raise ConfigError("Declare an explicit loopback bind address for each published service.")
            protocol = port.get("protocol", "tcp")
            if not 1 <= published <= 65535 or protocol not in ("tcp", "udp") or not _listener_host(host, env):
                raise ConfigError("Administration listeners must bind loopback, or the explicit acknowledged RFC1918 ADMIN_BIND_IP.")
            identity = (host, published, protocol)
            if identity in listeners:
                raise ConfigError("Conflicting published ports across enabled services.")
            listeners[identity] = service
        if service not in metadata:
            continue
        mounted = {row["target"] for row in spec.get("volumes", []) if not row.get("read_only", False)
                   and (row.get("source"), row["target"]) not in SYSTEM_BINDS}
        declared = {row["target"] for row in metadata[service]["state"]}
        if mounted != declared:
            raise ConfigError(f"Service {service} must classify every writable mount exactly once in state metadata.")
        for access in metadata[service]["access"]:
            if access["https_port"] in routes:
                raise ConfigError("Conflicting HTTPS routes across enabled modules.")
            routes[access["https_port"]] = service
            backend = route_backend(service, services)
            key = (backend["host_ip"], int(backend["published"]))
            if key in backends:
                raise ConfigError("Private routes must use distinct backends.")
            backends.add(key)
    if 'media' in ordered:
        releases.validate_model(ROOT, services)
    if runtime_checks:
        from service_config import validate_service_secrets
        validate_service_secrets(env, model)
        validate_storage(model)
    for (host, port, protocol), service in listeners.items():
        if not runtime_checks or service not in probe_services:
            continue
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        kind = socket.SOCK_STREAM if protocol == "tcp" else socket.SOCK_DGRAM
        try:
            with socket.socket(family, kind) as probe:
                probe.bind((host, port))
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                raise ConfigError(f"Required {protocol} port {port} is already occupied. No services changed.") from exc
            raise ConfigError(f"Cannot verify required {protocol} port {port}; check the selected bind address and host permissions.") from exc
    return model


def _service_changes(before, after):
    """List the services in the selection change, including dependencies."""
    return {"enable": sorted(after.keys() - before.keys()), "disable": sorted(before.keys() - after.keys())}


def plan(enable=None, disable=None):
    current = selected()
    candidate = _candidate(current, enable, disable)
    model = validate(candidate)
    metadata = metadata_for_services(candidate)
    services = sorted(model["services"])
    planned = {
        "schema_version": 1, "modules": candidate,
        "service_changes": _service_changes(metadata_for_services(current), metadata), "services": services,
        "compose_argv": shlex.join(["docker", *compose_args(files=compose_files(candidate))]),
        "routes": [{"service": service, **route} for service, item in metadata.items() for route in item["access"]],
        "storage": [{"service": service, "type": mount.get("type"), "source": mount.get("source"), "target": mount["target"], "read_only": mount.get("read_only", False)}
                    for service, spec in model["services"].items() for mount in spec.get("volumes", [])],
        "resources": {service: {**{key: spec[key] for key in ("mem_limit", "cpus", "shm_size") if key in spec},
                                "deploy": spec.get("deploy", {}).get("resources", {})}
                      for service, spec in model["services"].items()},
        "status": "NEEDS_CONFIGURATION", "next_action": "Review the plan and private access/storage policy; live readiness has not been tested.",
    }
    return planned


def _candidate(current, enable=None, disable=None):
    if enable and disable:
        raise ConfigError("Enable and disable are separate operations.")
    if enable:
        return resolve(list(dict.fromkeys([*current, enable])))
    if disable:
        entries = catalog()
        if disable not in entries:
            raise ConfigError("Unknown module. Check ./pi modules --catalog for available IDs.")
        remaining = [name for name in current if name != disable]
        needed_by = [name for name in remaining if disable in entries[name]["requires"]]
        if needed_by:
            raise ConfigError(f"Cannot disable {disable}. It is a dependency of {', '.join(needed_by)}. Review ./pi plan --disable {needed_by[0]} first.")
        return resolve(remaining, entries)
    return resolve(current)


def _write_selection(values):
    atomic_write(ROOT / "local" / "selection.json", json.dumps({"schema_version": 1, "modules": values}, indent=2) + "\n")


def _readiness(services):
    wait = 240 if "anime" in services else 180
    result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "doctor.py"), "--json", "--wait", str(wait), "--services", *services],
                            cwd=ROOT, capture_output=True, text=True, timeout=wait + 90)
    if result.returncode:
        raise ConfigError("New module services did not pass bounded doctor checks. Their output is private; run ./pi doctor after resolving the service issue.")


def _routes(action, module_ids, changes):
    from access import module_routes
    result = module_routes(action, module_ids, changes=changes)
    status = result.get("status") if isinstance(result, dict) else result
    if status not in ("PASS", "NEEDS_CONFIGURATION"):
        raise ConfigError("Private route registration failed; verify owned route state.")
    return status


def retained_data(model, service, project, *, targets=None, seeds=None):
    """Check storage even when Docker lost every container. Never mount a volume."""
    for mount in model["services"][service].get("volumes", []):
        if targets is not None and mount["target"] not in targets:
            continue
        if mount.get("read_only") or (mount.get("source"), mount["target"]) in SYSTEM_BINDS:
            continue
        if mount["type"] == "bind":
            source = Path(mount["source"])
            if source.is_symlink() or source.parent.is_symlink():
                return True
            try:
                for entry in source.iterdir():
                    original = (seeds or {}).get(entry)
                    if (not original or entry.is_symlink() or not entry.is_file()
                            or not original.is_file() or original.is_symlink()
                            or entry.stat().st_size != original.stat().st_size
                            or entry.read_bytes() != original.read_bytes()):
                        return True
            except FileNotFoundError:
                if not source.exists():
                    continue
                return True
            except OSError:
                return True
        elif mount["type"] == "volume":
            key = mount.get("source")
            if not key:
                raise ConfigError("Cannot verify storage for an anonymous volume.")
            name = model.get("volumes", {}).get(key, {}).get("name") or f"{project}_{key}"
            # A volume can outlive its container. Never mount it to check contents.
            matches = docker("volume", "ls", "--filter", f"name={name}", "--format", "{{.Name}}").stdout.split()
            if name in matches:
                return True
    return False


def _check_media_dependency(model, added, env):
    # A legacy gateway exposed /anime/ on the owner listener. Check the actual
    # running Media release before adding the new isolated Anime endpoints.
    if 'anime' not in added or 'media-vpn' in added:
        return
    from backup import inventory
    media = metadata_for_services(['media'])
    records = inventory(model, sorted(media), env['COMPOSE_PROJECT_NAME'],
                        {name: row['state'] for name, row in media.items()})
    releases.require_matching(ROOT, model['services'], records)
    for row in records:
        if not row['was_running'] or row['image_reference'] != model['services'][row['service']]['image']:
            raise ConfigError('Update the running Media installation to this reviewed revision before enabling Anime.')


def _check_reenable(model, files, added, metadata, env):
    """An old app must return on its own image and storage before a scoped update."""
    from access import check_unpublished, enrolled_services
    installed = set(run_compose("ps", "--all", "--services", *added, files=files).stdout.split())
    retained = sorted(installed.intersection(added))
    protected = enrolled_services().intersection(added)
    if protected:
        # A gateway can use the same network namespace or reach its stateful
        # dependency over a private socket. Preserve both enrollment boundaries.
        namespaces = {network_owner(name, model["services"]) for name in protected}
        dependencies = {dep for name in protected for dep in model["services"][name].get("depends_on", {})}
        protected.update(name for name in added
                         if any(row["kind"] == "essential" for row in metadata[name]["state"])
                         and (name in dependencies or network_owner(name, model["services"]) in namespaces))
    if protected - installed:
        raise ConfigError("An enrolled app has no retained container. Verify its state and review enrollment in docs/access.md before enabling it.")
    for service in set(added) - installed:
        targets = {row["target"] for row in metadata[service]["state"] if row["kind"] == "essential"}
        if retained_data(model, service, env["COMPOSE_PROJECT_NAME"], targets=targets):
            raise ConfigError("Essential state exists without a retained container. Preserve the data and verify the original image and storage using docs/access.md.")
    if retained:
        from backup import inventory
        policies = {name: metadata[name]["state"] for name in retained}
        try:
            records = inventory(model, retained, env["COMPOSE_PROJECT_NAME"], policies)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ConfigError("Could not verify the retained container inventory. Inspect it privately before re-enabling.") from None
        for record in records:
            service = record["service"]
            if record["was_running"]:
                raise ConfigError("A retained service is already running. Verify inventory and selection before enabling it.")
            image = model["services"][service].get("image")
            if not isinstance(image, str) or not re.search(r"@sha256:[a-f0-9]{64}$", image) or image != record["image_reference"]:
                raise ConfigError("The retained image differs from the reviewed pin. Re-enable at the prior revision before a backed-up update. See docs/access.md.")
            essential = [mount for mount in record["mounts"] if mount["kind"] == "essential"]
            if service in protected:
                for mount in essential:
                    if mount["type"] != "bind":
                        continue
                    path = Path(mount["source"])
                    if service == "anime":
                        from lib.recovery import private_file
                        private_file(path / "owner.json", "Enrolled Anime library")
                    elif not any(path.iterdir()):
                        raise ConfigError("An enrolled app has empty state. Recover its data or review replacement enrollment in docs/access.md.")
        releases.require_matching(ROOT, model["services"], records)
    check_unpublished(model, env, added)
    return retained


def change(enable=None, disable=None, dry_run=False, *, require_unenrolled=False):
    reject_root()
    if dry_run:
        current = selected()
        candidate = _candidate(current, enable, disable)
        # Strict dry-run contract: read metadata only, no Docker or lock/file writes.
        changes = _service_changes(metadata_for_services(current), metadata_for_services(candidate))
        option = f"--enable {enable}" if enable else f"--disable {disable}"
        next_action = ("Desired selection already matches. No service changes planned." if candidate == current
                       else f"Dry run only. Run ./pi plan {option} to validate the proposed selection.")
        return {"modules": candidate, "service_changes": changes, "status": "NEEDS_CONFIGURATION", "next_action": next_action}
    with command_lock():
        from access import PartialRouteError, undo_module_routes
        current = selected()
        candidate = _candidate(current, enable, disable)
        if candidate == current:
            return {"modules": current, "status": "PASS", "next_action": "Desired selection already matches; no services changed."}
        before_metadata = metadata_for_services(current)
        after_metadata = metadata_for_services(candidate)
        changes = _service_changes(before_metadata, after_metadata)
        added, removed = changes["enable"], changes["disable"]
        from update import deployment_state, require_resolved
        require_resolved(deployment_state(root=ROOT), added + removed)
        if added:
            from access import enrolled_services, owned_routes
            from service_config import check_docker_versions
            if require_unenrolled and set(added) & enrolled_services():
                raise ConfigError("Enrollment changed. Review it before enabling the module in guided setup.")
            # Enable rollback must never remove a listener that predated this change.
            if any(row["service"] in added for row in owned_routes(ROOT / "local/routes-owned.json")):
                raise ConfigError("A disabled service still owns a private route. Reconcile it using docs/access.md before enabling it.")
            check_docker_versions()
        candidate_model = validate(candidate, probe_services=added)
        old_files, new_files = compose_files(current), compose_files(candidate)
        running_before = set(run_compose("ps", "--status", "running", "--services", files=old_files).stdout.split())
        if set(added) & running_before:
            raise ConfigError("An unselected service is already running. Reconcile inventory and selection before enablement.")
        retained = []
        if added:
            from service_config import validate_services, prepare_bind_directories
            env = load_env()
            validate_services(env, added)
            _check_media_dependency(candidate_model, added, env)
            retained = _check_reenable(candidate_model, new_files, added, after_metadata, env) or []
            activating = {name: candidate_model["services"][name] for name in added}
            prepare_bind_directories({"services": activating}, env)
            releases.stage(ROOT, activating)
        core_before = run_compose("ps", "--all", "--quiet", *CORE, files=old_files).stdout.split()
        path = ROOT / "local" / "selection.json"
        original = path.read_bytes()
        changed_modules = sorted(set(candidate) - set(current) if enable else set(current) - set(candidate))
        route_changes = []
        attempted_stop = False
        try:
            if added:
                run_compose("up", "-d", "--no-deps", "--pull", "never", *added, files=new_files, timeout=300 if "anime" in added else 180)
                _write_selection(candidate)
                _readiness(added)
                route_status = _routes("enable", changed_modules, route_changes)
                fresh = sorted(set(added) - set(retained))
                if fresh and env.get("COMPOSE_PROJECT_NAME"):
                    from update import record_clean_deployment
                    record_clean_deployment(candidate_model, fresh, env["COMPOSE_PROJECT_NAME"])
            else:
                # Stop with the previous model so removed service definitions still
                # exist. Keep containers and volumes for nondestructive re-enable.
                route_status = _routes("disable", changed_modules, route_changes)
                attempted_stop = True
                run_compose("stop", *removed, files=old_files, timeout=180)
                _write_selection(candidate)
            core_after = run_compose("ps", "--all", "--quiet", *CORE, files=new_files).stdout.split()
            if core_after != core_before:
                raise ConfigError("Core container identity changed during the module operation; review concurrent operations.")
        except (ConfigError, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
            rollback_ok = not isinstance(exc, PartialRouteError)
            try:
                if path.read_bytes() != original:
                    atomic_write(path, original)
                selection_restored = True
            except OSError:
                selection_restored = rollback_ok = False
            try:
                if added and route_changes:
                    undo_module_routes("enable", route_changes)
            except (ConfigError, OSError, ValueError):
                rollback_ok = False
            try:
                if added:
                    run_compose("stop", *added, files=new_files, timeout=180)
                previously_running = sorted(set(removed) & running_before)
                if attempted_stop and previously_running:
                    runtime = sorted(releases.MOUNTS.keys() & set(previously_running))
                    if runtime:
                        # Keep legacy and damaged installations stopped even when
                        # rolling back a failed selection or route change.
                        from backup import inventory
                        inventory(_model(old_files), runtime, load_env()["COMPOSE_PROJECT_NAME"],
                                  {name: before_metadata[name]["state"] for name in runtime})
                    run_compose("start", *previously_running, files=old_files, timeout=180)
                if removed and route_changes and selection_restored:
                    undo_module_routes("disable", route_changes)
            except (ConfigError, OSError, subprocess.SubprocessError, ValueError):
                rollback_ok = False
            message = ("Module change failed; previous selection restored and data retained." if selection_restored
                       else "Module change failed. Verify and recover the previous selection before retrying.")
            if not rollback_ok:
                message += " Changes may be partial. Verify service state, Serve listeners and private route ownership using docs/access.md before retrying."
            raise ConfigError(message) from None
        return {"modules": candidate, "services_changed": added or removed, "status": route_status,
                "next_action": "Verify allowed and denied clients, HTTPS access, and application authentication; no live access guarantee is implied."}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pi", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("modules")
    listing.add_argument("--catalog", action="store_true", help="Browse available modules without local configuration or Docker.")
    planner = commands.add_parser("plan")
    group = planner.add_mutually_exclusive_group()
    group.add_argument("--enable")
    group.add_argument("--disable")
    for command in ("enable", "disable"):
        item = commands.add_parser(command)
        item.add_argument("module")
        item.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "modules":
            enabled = None if args.catalog else set(selected())
            result = []
            for name, data in catalog().items():
                row = {"id": name, "description": data["description"], "requires": data["requires"]}
                if args.catalog:
                    row["guide"] = f"modules/{name}/README.md"
                else:
                    row["enabled"] = name in enabled
                result.append(row)
        elif args.command == "plan":
            result = plan(args.enable, args.disable)
        else:
            result = change(enable=args.module if args.command == "enable" else None,
                            disable=args.module if args.command == "disable" else None, dry_run=args.dry_run)
        print(json.dumps(result, indent=2))
    except (ConfigError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc) if isinstance(exc, ConfigError) else "Module operation failed; inspect private local state.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
