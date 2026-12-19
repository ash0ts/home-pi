#!/usr/bin/env python3
"""Read-only, redacted runtime observations; owner evidence stays a separate scope."""

import argparse
from datetime import datetime, timedelta, timezone
import http.client
import ipaddress
import json
from pathlib import Path
import re
import shutil
import ssl
import stat
import subprocess
import sys
import time

import access
import modules
import releases
from service_config import verify_secret_mounts, check_engine_version
from lib.config import (ConfigError, ROOT, atomic_write, command_lock, docker, load_env,
                        parse_compose_model, reject_root, run_compose)
from lib.recovery import WRITER_MARKER, full_backup_status

STATUSES = {"PASS", "FAIL", "SKIP", "NEEDS_CONFIGURATION"}
SERVICE_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
NAME_RE = re.compile(r"^(?=.{1,253}\.?$)[A-Za-z0-9_](?:[A-Za-z0-9_.-]*[A-Za-z0-9_])?\.?$")
# Health URLs can differ from the user-facing paths in the module catalog.
HEALTH_PATHS = {"netdata": "/api/v1/info", "portainer": "/api/status"}
HOME = {
    "router_support": ("owner", "Review router ownership, model, supported firmware, and update responsibility."),
    "router_access": ("owner", "Review actual Wi-Fi, WPS, WAN administration, UPnP, port mappings, and exceptions."),
    "network_boundary": ("network", "Test IPv4/IPv6 direct and proxy paths from trusted, denied, and external clients."),
    "segmentation": ("network", "Test real guest and IoT isolation and intended service exceptions."),
    "accounts": ("owner", "Confirm unique credentials, MFA/passkeys, tailnet device review, and offline recovery."),
    "endpoints": ("owner", "Verify supported endpoints, SSH configuration, and a second management session."),
    "dns_coverage": ("network", "Test normal-client DNS, blocked fixture, IPv6, browser/VPN overrides, and policy exceptions."),
    "continuity": ("network", "Run the authorized DNS outage and return-to-normal drill with alternate management."),
    "recovery": ("owner", "Verify encrypted off-device backups, isolated application restore, and matching-data rollback."),
    "ongoing_operation": ("owner", "Verify backup schedule, disk/stale-backup alerts, and independent observer if claimed."),
}


def utcnow():
    return datetime.now(timezone.utc)


def stamp(moment=None):
    return (moment or utcnow()).isoformat(timespec="seconds").replace("+00:00", "Z")


def check(identifier, status, evidence, next_action="", *, module="core", scope="runtime", method="automatic", required=True, observed_at=None):
    return {"id": identifier, "module": module, "scope": scope, "status": status,
            "method": method, "observed_at": observed_at or stamp(), "evidence": evidence,
            "next_action": next_action, "required": required}


def home_checks(path, now=None):
    """Accept fresh, explicit manual observations; never echo input free text."""
    now = now or utcnow()
    rows = {}
    valid = False
    try:
        path = Path(path)
        if path.is_symlink() or path.stat().st_mode & 0o077 or path.stat().st_size > 65536:
            raise ValueError("private evidence file required")
        payload = json.loads(path.read_text())
        if payload.get("schema_version") != 1 or not isinstance(payload.get("checks"), list):
            raise ValueError("schema")
        for item in payload["checks"]:
            identifier = item.get("id")
            if identifier not in HOME or identifier in rows:
                raise ValueError("unknown or duplicate check")
            rows[identifier] = item
        valid = True
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    result = []
    for identifier, (scope, action) in HOME.items():
        item = rows.get(identifier, {}) if valid else {}
        observed = None
        status = "NEEDS_CONFIGURATION"
        evidence = "Required owner/client observation is missing, invalid, or stale."
        try:
            when = datetime.fromisoformat(item["observed_at"].replace("Z", "+00:00"))
            if (when.tzinfo is None or not now - timedelta(days=30) <= when <= now + timedelta(minutes=5)
                    or item.get("method") != "manual" or item.get("scope") != scope
                    or item.get("evidence_supplied") is not True
                    or item.get("status") not in {"PASS", "FAIL", "NEEDS_CONFIGURATION"}):
                raise ValueError("invalid observation")
            status = item["status"]
            observed = stamp(when.astimezone(timezone.utc))
            evidence = "Fresh owner-supplied observation recorded; underlying evidence remains private."
        except (KeyError, ValueError, TypeError, AttributeError):
            pass
        result.append(check("home." + identifier, status, evidence, "" if status == "PASS" else action,
                            module="home-baseline", scope=scope, method="manual", observed_at=observed))
    return result


def selected_services(model, env, requested=None):
    services = model.get("services", {})
    if not isinstance(services, dict) or not services or any(not SERVICE_RE.fullmatch(name) for name in services):
        raise ConfigError("Compose returned invalid service identifiers.")
    # The managed Compose invocation already applies the sole desired selection.
    active = set(services)
    if requested:
        if set(requested) - active:
            raise ConfigError("Requested doctor services are missing or disabled in the desired selection.")
        active = set(requested)
    return sorted(active)


def container_observation(service):
    response = run_compose("ps", "--all", "--quiet", service, check=False)
    ids = response.stdout.split()
    if response.returncode or len(ids) != 1 or not re.fullmatch(r"[a-fA-F0-9]{12,64}", ids[0]):
        return check("container." + service, "FAIL", "Expected exactly one managed container; it is absent or unavailable.",
                     "Create only this enabled service with the managed Compose command, then rerun doctor.", module=service), None, []
    # Excludes environment, labels, logs, health output, and command arguments.
    template = '[{{json .State.Status}},{{with index .State "Health"}}{{json .Status}}{{else}}"none"{{end}},{{json .Mounts}}]'
    response = docker("inspect", "--format", template, ids[0], check=False)
    try:
        state, health, mounts = json.loads(response.stdout)
        if response.returncode or state not in {"created", "running", "paused", "restarting", "removing", "exited", "dead"}:
            raise ValueError("state")
        if health not in {"none", "starting", "healthy", "unhealthy"} or not isinstance(mounts, list):
            raise ValueError("health")
    except (ValueError, TypeError):
        return check("container." + service, "FAIL", "Container state inspection failed.",
                     "Check daemon/container access privately and rerun doctor.", module=service), None, []
    ready = state == "running" and health in {"none", "healthy"}
    evidence = "Container is running" + (" and its native/configured healthcheck is healthy." if health == "healthy" else "; no native healthcheck is defined.")
    if not ready:
        evidence = "Container is not running or its healthcheck is not ready."
    return check("container." + service, "PASS" if ready else "FAIL", evidence,
                 "" if ready else "Inspect this service privately; wait for startup or repair its configuration.", module=service), ids[0], mounts


def http_endpoint(service, model, routes=None):
    if service == "pihole":
        value = model["services"][service].get("environment", {}).get("FTLCONF_webserver_port", "80")
        # Initial host-mode Pi-hole supports a specific loopback HTTP listener.
        match = re.fullmatch(r"(?:127\.0\.0\.1:)?([0-9]+)", str(value))
        return (int(match[1]), "http", "/admin/") if match else None
    if routes is None:
        routes = access.route_definitions(model)
    if service not in routes:
        return None
    _, scheme, path, _ = routes[service]
    try:
        port = modules.route_backend(service, model["services"])
    except ConfigError:
        return None
    if port.get("host_ip") != "127.0.0.1":
        return None
    value = str(port.get("published", ""))
    if value.isdigit() and 0 < int(value) <= 65535:
        return int(value), scheme.removesuffix("+insecure"), HEALTH_PATHS.get(service, path)
    return None


def http_observation(service, endpoint):
    if endpoint is None:
        return check("http." + service, "NEEDS_CONFIGURATION", "No supported local backend endpoint is declared.",
                     "Declare a tested local backend and verify the separate private HTTPS route.", module=service)
    port, scheme, path = endpoint
    connection = None
    try:
        if scheme == "https":
            # These two upstream backends use self-signed certificates. This checks
            # local liveness only; never claim external TLS trust or proxy auth.
            local_probe = (service, port, path) in {("webtop", 3002, "/"), ("portainer", 9443, "/api/status")}
            context = ssl._create_unverified_context() if local_probe else ssl.create_default_context()
            connection = http.client.HTTPSConnection("127.0.0.1", port, timeout=3, context=context)
        else:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        connection.request("GET", path)
        code = connection.getresponse().status
        if service in access.MEDIA_LISTENER_PROBES and code != 401:
            return check("http." + service, "FAIL", "The media endpoint did not require its expected login.",
                         "Keep the media route private and verify both gateway password files and the gateway configuration.", module=service)
        ready = 200 <= code < 400 or code in {401, 403}
        detail = "Local backend responded; authenticated use and private HTTPS trust are separate checks."
        if code in {401, 403}:
            detail = "Local backend requires authentication; liveness only, login has not been tested."
        return check("http." + service, "PASS" if ready else "FAIL", detail if ready else "Backend returned an unsuccessful status.",
                     "" if ready else "Review service startup and backend listener privately.", module=service)
    except (OSError, http.client.HTTPException):
        return check("http." + service, "FAIL", "Local HTTP/TLS backend could not be reached.",
                     "Check service readiness and listener settings; do not disable proxy certificate validation.", module=service)
    finally:
        if connection:
            connection.close()


def upstream_observation(container_id, spec):
    wanted = spec.get("environment", {}).get("FTLCONF_dns_upstreams", "")
    expected = [value.strip() for value in re.split(r"[;\n]", str(wanted)) if value.strip()]
    response = docker("exec", container_id, "pihole-FTL", "--config", "dns.upstreams", check=False)
    raw = response.stdout.strip()
    actual = [value.strip().strip('\"\'') for value in raw[1:-1].split(",") if value.strip()] if raw.startswith("[") and raw.endswith("]") else []
    okay = response.returncode == 0 and bool(expected) and actual == expected
    return check("pihole.upstreams", "PASS" if okay else "FAIL",
                 "Effective FTL upstreams match the declared configuration." if okay else "Effective FTL upstreams could not be verified against declared configuration.",
                 "" if okay else "Use FTLCONF_dns_upstreams and recreate only Pi-hole after checking existing state.", module="pihole")


def tailscale_observation(container_id):
    response = docker("exec", container_id, "tailscale", "status", "--json", check=False)
    try:
        state = json.loads(response.stdout).get("BackendState")
    except (ValueError, AttributeError):
        state = None
    if state in {"NeedsLogin", "NeedsMachineAuth", "NoState"}:
        return check("tailscale.enrollment", "NEEDS_CONFIGURATION", "Tailscale enrollment/authorization is pending.",
                     "Enroll or approve this node privately; preserve its existing persistent state.", module="tailscale")
    okay = response.returncode == 0 and state == "Running"
    return check("tailscale.enrollment", "PASS" if okay else "FAIL",
                 "Tailscale backend is running; client grants and reachability require separate tests." if okay else "Tailscale backend is unavailable or stopped.",
                 "" if okay else "Inspect Tailscale privately; verify state mount and daemon readiness.", module="tailscale")


def dns_query(server, name, tcp=False):
    args = ["dig", "+time=2", "+tries=1", "+noall", "+comments", "+answer"]
    if tcp:
        args.append("+tcp")
    args.extend(["@" + server, name, "A"])
    try:
        response = subprocess.run(args, capture_output=True, text=True, timeout=5, check=False)
    except FileNotFoundError:
        return "missing", []
    except subprocess.TimeoutExpired:
        return "failed", []
    match = re.search(r"status: ([A-Z]+),", response.stdout)
    status = match[1] if match and response.returncode == 0 else "failed"
    answers = []
    for line in response.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 5 and fields[3] == "A":
            try:
                answers.append(str(ipaddress.IPv4Address(fields[4])))
            except ipaddress.AddressValueError:
                pass
    return status, answers


def dns_observations(env):
    server = env.get("DNS_PROBE_SERVER", "")
    permitted = env.get("DNS_PROBE_NAME", "example.com")
    blocked = env.get("DNS_BLOCK_TEST_NAME", "")
    expected = env.get("DNS_BLOCK_TEST_ADDRESS", "")
    try:
        ipaddress.ip_address(server)
        if not NAME_RE.fullmatch(permitted):
            raise ValueError("name")
    except ValueError:
        return [check("dns.configuration", "NEEDS_CONFIGURATION", "DNS probe target is not explicitly configured.",
                      "Set DNS_PROBE_SERVER to an in-scope resolver address and DNS_PROBE_NAME to a permitted name.", module="pihole", scope="network")]
    results = []
    for tcp in (False, True):
        mode = "tcp" if tcp else "udp"
        status, answers = dns_query(server, permitted, tcp)
        okay = status == "NOERROR" and bool(answers) and all(ipaddress.ip_address(a).is_global for a in answers)
        result = "NEEDS_CONFIGURATION" if status == "missing" else ("PASS" if okay else "FAIL")
        results.append(check("dns." + mode, result,
                             "Declared resolver returned a permitted public A answer." if okay else "Permitted DNS response was unavailable or unusable.",
                             "" if okay else "Install dig and verify permitted resolution over this transport on the declared resolver.", module="pihole", scope="network"))
    try:
        if not NAME_RE.fullmatch(blocked):
            raise ValueError("fixture")
        if expected not in {"NXDOMAIN", "NODATA"}:
            expected = str(ipaddress.IPv4Address(expected))
    except ValueError:
        results.append(check("dns.blocking", "NEEDS_CONFIGURATION", "Controlled DNS blocking fixture/expected response is missing.",
                             "Configure a controlled blocked name and DNS_BLOCK_TEST_ADDRESS (IPv4, NXDOMAIN, or NODATA).", module="pihole", scope="network"))
        return results
    for tcp in (False, True):
        status, answers = dns_query(server, blocked, tcp)
        okay = ((expected == "NXDOMAIN" and status == "NXDOMAIN") or
                (expected == "NODATA" and status == "NOERROR" and not answers) or
                (expected not in {"NXDOMAIN", "NODATA"} and status == "NOERROR" and answers == [expected]))
        results.append(check("dns.blocking." + ("tcp" if tcp else "udp"), "PASS" if okay else ("NEEDS_CONFIGURATION" if status == "missing" else "FAIL"),
                             "Configured blocked fixture produced its expected response." if okay else "Blocked fixture did not produce the configured response.",
                             "" if okay else "Verify fixture membership, client group, and configured blocking mode without saving browsing history.", module="pihole", scope="network"))
    return results


def disk_observations(mounts):
    volume_paths = {item.get("Source", "") for item in mounts if item.get("RW") and item.get("Type") == "volume"}
    paths = {str(ROOT)}
    paths.update(item.get("Source", "") for item in mounts
                 if item.get("RW") and item.get("Type") in {"bind", "volume"}
                 and (item.get("Source"), item.get("Destination")) not in modules.SYSTEM_BINDS)
    result = []
    for index, path in enumerate(sorted(paths - {""})):
        try:
            usage = shutil.disk_usage(path)
            if usage.total <= 0:
                raise OSError("Filesystem capacity is unavailable.")
            okay = usage.free / usage.total >= 0.20
            result.append(check("disk." + str(index), "PASS" if okay else "FAIL",
                                "State filesystem has at least 20 percent free." if okay else "State filesystem is below the proposed 20 percent free threshold.",
                                "" if okay else "Review retention and backup/storage usage on the affected state filesystem."))
        except OSError:
            # Docker-owned volume paths may be unreadable to the checkout owner.
            # Keep capacity unverified without rolling back a healthy application.
            module = "home-baseline" if path in volume_paths else "core"
            result.append(check("disk." + str(index), "NEEDS_CONFIGURATION", "A state filesystem is not accessible from this host.",
                                "Verify capacity on the Docker host with authorized access; do not change Docker data-directory permissions.",
                                module=module))
    return result


OWNERSHIP_TARGETS = {"webtop": "/config", "speedtest-tracker": "/config", "syncthing": "/var/syncthing",
                     "torrserver": "/config", "anime": "/data", "private-chat": "/run/chat"}


def ownership_observation(service, spec, mounts):
    environment = spec.get("environment", {})
    target = OWNERSHIP_TARGETS.get(service, "/config")
    try:
        if "PUID" in environment and "PGID" in environment:
            owner = int(environment["PUID"]), int(environment["PGID"])
        else:
            uid_str, gid_str = str(spec["user"]).split(":", 1)
            owner = int(uid_str), int(gid_str)
        mount = next(item for item in mounts if item.get("Destination") == target)
        path = Path(mount["Source"])
        metadata = path.lstat()
        okay = (metadata.st_uid, metadata.st_gid) == owner and stat.S_ISDIR(metadata.st_mode)
        if service in {"anime", "torrserver", "private-chat"}:
            okay &= not path.parent.is_symlink() and stat.S_IMODE(metadata.st_mode) == 0o700
        if service == "anime":
            for name in ("owner.json", "read.json", "home.json"):
                try:
                    info = (path / name).lstat()
                except FileNotFoundError:
                    continue  # Sections are created independently on the first save.
                okay &= (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                         and stat.S_IMODE(info.st_mode) == 0o600 and (info.st_uid, info.st_gid) == owner)
        return check("ownership." + service, "PASS" if okay else "FAIL",
                     "Config mount directory matches declared PUID/PGID." if okay else "Config ownership, file type or private permissions differ from the expected settings.",
                     "" if okay else "Inspect current data ownership before changing it; preserve existing state and use this service's supported migration.", module=service)
    except (KeyError, ValueError, OSError, StopIteration, TypeError):
        return check("ownership." + service, "NEEDS_CONFIGURATION", "Config mount ownership could not be verified on this host.",
                     "Run doctor on the Docker host and verify mount ownership against declared PUID/PGID.", module=service)


def firewall_observation():
    try:
        response = docker("info", "--format", "{{json .FirewallBackend}}", check=False)
        backend = json.loads(response.stdout).get("Driver")
        if response.returncode == 0 and backend in {"iptables", "nftables"}:
            return check("docker.firewall_backend", "PASS", "Docker reports the " + backend + " firewall backend; this does not verify effective access rules.",
                         "Test host and forwarded traffic from separate allowed/denied clients.", module="home-baseline")
    except (ConfigError, ValueError, AttributeError, OSError):
        pass
    return check("docker.firewall_backend", "NEEDS_CONFIGURATION", "Docker firewall backend could not be observed with this daemon/API.",
                 "Inspect actual daemon configuration and IPv4/IPv6 rules on the Docker host.", module="home-baseline")


def engine_observation():
    try:
        version = docker("version", "--format", "{{.Server.Version}}").stdout
    except (ConfigError, OSError):
        return check("docker.engine", "NEEDS_CONFIGURATION", "Docker Engine version is unavailable.",
                     "Check access to the Docker server and rerun doctor.", module="home-baseline")
    try:
        check_engine_version(version)
    except ConfigError as exc:
        return check("docker.engine", "FAIL", "Cannot confirm the minimum Engine version for loopback publishing.",
                     str(exc), module="home-baseline")
    return check("docker.engine", "PASS", "Docker Engine meets the minimum for loopback publishing.", module="home-baseline")


def storage_observation(model):
    try:
        modules.validate_storage(model)
    except (OSError, RuntimeError):
        return check("storage.mounts", "FAIL", "Expected state storage could not be verified.",
                     "Check local/storage.json, actual mounts and device identities before writing or restarting.",
                     module="home-baseline")
    return check("storage.mounts", "PASS", "Selected binds meet the declared filesystem requirements.",
                 module="home-baseline")


def writer_observation():
    marker = ROOT / WRITER_MARKER
    try:
        marker.lstat()
    except FileNotFoundError:
        return check("backup.writer", "PASS", "No pending backup writer record.", module="home-baseline")
    except OSError:
        return check("backup.writer", "NEEDS_CONFIGURATION", "Cannot check the backup writer record.",
                     "Verify private directory access before scheduling backups.", module="home-baseline")
    return check("backup.writer", "FAIL", "A backup has paused a service or its recovery is unconfirmed.",
                 "If a backup is running, wait for it to finish. Otherwise check local/backup-writer.json and follow docs/recovery.md before retrying.",
                 module="home-baseline")


def household_observations(model, env):
    """Check the entire selection once, outside service-specific readiness retries."""
    desired = set(model["services"])
    rows = [engine_observation(), storage_observation(model), writer_observation(),
            check("backup.full", *full_backup_status(ROOT, desired, utcnow()), module="home-baseline")]
    if "tailscale" in desired:
        for service, status, evidence, action in access.audit_routes(model, env):
            rows.append(check("access." + service, status, evidence, action, module="home-baseline", scope="network"))
    return rows


def listener_observation(service, container_id, spec):
    if service == "pihole":
        output = docker("exec", container_id, "pihole-FTL", "--config", "webserver.port", check=False)
        dns = docker("exec", container_id, "pihole-FTL", "--config", "dns.listeningMode", check=False)
        mode = str(spec.get('environment', {}).get('FTLCONF_dns_listeningMode', 'local')).lower()
        okay = (mode in {'local', 'all'} and not output.returncode and not dns.returncode
                and output.stdout.strip().strip('"') == "127.0.0.1:8081"
                and dns.stdout.strip().strip('"').lower() == mode)
    elif spec.get("ports"):
        response = docker("inspect", "--format", "{{json .NetworkSettings.Ports}}", container_id, check=False)
        try:
            okay = response.returncode == 0 and access.bindings_match(spec["ports"], json.loads(response.stdout))
        except ValueError:
            okay = False
    else:
        return None
    return check("listeners." + service, "PASS" if okay else "FAIL",
                 "Effective listeners match declared access configuration; remote denial remains untested." if okay else "Effective listeners differ from declared access configuration or could not be read.",
                 "" if okay else "Review actual listeners and recreate only this service after validating the access recovery route.", module=service)


def media_observations(service, container_id, model, mounts):
    """Inspect running boundaries separately from HTTP liveness and device policy."""
    spec = model['services'][service]
    results = []

    def report(name, okay, evidence, action, *, required=True):
        results.append(check(name + '.' + service, 'PASS' if okay else 'FAIL',
                             evidence if okay else 'Could not confirm ' + name + ' for ' + service + '.',
                             '' if okay else action, module=service, required=required))

    if service in releases.MOUNTS:
        try:
            releases.verify_mounts(ROOT, service, mounts, spec)
            verified = True
        except (ConfigError, OSError):
            verified = False
        report('release', verified, 'Verified running release files against the checkout pins.',
               'Hold changes and review docs/release-snapshots.md. Keep the deployed files intact.')
    if service in access.MEDIA_LISTENER_PROBES:
        try:
            access.verify_media_listener(service, http_endpoint(service, model)[0])
            verified = True
        except (ConfigError, TypeError):
            verified = False
        report('gateway', verified, 'Expected login and listener boundaries observed locally.',
               'Check both owner routes and the playback-only route before granting device access.')
    if service in {'torrserver', 'media-gateway', 'anime-bridge', 'anime', 'webtop', 'private-chat'}:
        expected = 'none'
        if service not in {'anime', 'private-chat'}:
            owner = run_compose('ps', '--quiet', 'gluetun' if service == 'webtop' else 'media-vpn').stdout.strip()
            if not re.fullmatch('[a-f0-9]{64}', owner):
                raise ConfigError('Cannot identify the active VPN namespace.')
            expected = 'container:' + owner
        actual = docker('inspect', '--format', '{{.HostConfig.NetworkMode}}', container_id).stdout.strip()
        report('namespace', actual == expected, 'Expected container network namespace observed.',
               'Check the application and its network namespace before using it.')
    if service == 'anime-gateway':
        expected = model['networks']['anime-private']
        actual = docker('inspect', '--format', '{{.HostConfig.NetworkMode}}', container_id).stdout.strip()
        verified = False
        if actual and actual == expected.get('name'):
            template = '[{{json .Driver}},{{json .Options}},{{len .Containers}},{{json .EnableIPv6}}]'
            driver, options, members, ipv6 = json.loads(docker('network', 'inspect', '--format', template, actual).stdout)
            verified = (driver == 'bridge' and members == 1 and ipv6 is False and isinstance(options, dict)
                        and all(options.get('com.docker.network.bridge.' + flag) == 'false'
                                for flag in ('enable_icc', 'enable_ip_masquerade')))
        report('namespace', verified, 'The owner gateway uses its dedicated bridge.',
               'Check the dedicated network, peer isolation and gateway bindings.')
    if service == 'private-chat':
        from lib.chat_model import verify_mounts
        try:
            verify_mounts(ROOT, mounts)
            verified = True
        except (OSError, ConfigError):
            verified = False
        report('mounts', verified, 'Only the model and private socket directory are mounted from the host.',
               'Disable Chat and inspect its mounts before using the model.')
    if spec.get('secrets'):
        try:
            verify_secret_mounts(model, service, mounts, container_id)
            verified = True
        except (ConfigError, OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            verified = False
        report('secrets', verified, 'Running private mounts match the configured mode-0600 files.',
               'Check owner, links and mode. Recreate the affected services after a credential change.')
    if service == 'anime':
        response = docker('exec', container_id, 'python', '-B', '/app/server.py', '--sources',
                          check=False, timeout=8)
        report('providers', response.returncode == 0, 'Every active source has a recent successful check.',
               'Open Library and review Sources. Wait for a full poll before approving releases.',
               required=False)
    return results


def collect(env, model, services):
    results = []
    mounts = []
    entries = modules.catalog()
    routes = access.route_definitions(model, entries)
    known = set(modules.CORE) | {name for entry in entries.values() for name in entry["services"]}
    for service in sorted((known | set(model.get("services", {}))) - set(services)):
        results.append(check("container." + service, "SKIP", "Service is disabled or outside the requested check scope.",
                             module=service, required=False))
    for service in services:
        try:
            observation, container_id, service_mounts = container_observation(service)
            results.append(observation)
            mounts.extend(service_mounts)
            if not container_id:
                continue
            listener = listener_observation(service, container_id, model["services"][service])
            if listener:
                results.append(listener)
            if service in routes:
                results.append(http_observation(service, http_endpoint(service, model, routes)))
            if service == "pihole":
                results.append(upstream_observation(container_id, model["services"][service]))
                results.extend(dns_observations(env))
            if service == "tailscale":
                results.append(tailscale_observation(container_id))
            if service in releases.MOUNTS or service in {"media-vpn", "gluetun", "webtop", "private-chat"}:
                results.extend(media_observations(service, container_id, model, service_mounts))
            if service in OWNERSHIP_TARGETS:
                results.append(ownership_observation(service, model["services"][service], service_mounts))
        except (ConfigError, OSError, ValueError, TypeError):
            results.append(check("probe." + service, "FAIL", "A runtime probe could not complete safely.",
                                 "Check daemon access and service configuration privately; no raw diagnostic output is included.", module=service))
    results.extend(disk_observations(mounts))
    return results


def successful(checks, home_baseline=False):
    return all(item["status"] in {"PASS", "SKIP"} for item in checks
               if item["required"] and (home_baseline or item["module"] != "home-baseline"))


def print_summary(report, operations=False):
    checks = report["checks"]
    services = report["services"]
    scope = "Requested services" if report["runtime_scope"] == "selected-services" else "Selected services"
    print(f'{scope} — {"ready" if report["runtime_ready"] else "need attention"}')
    if services:
        print("  " + ", ".join(services))
    if not services:
        print("Household checks unavailable until the service selection can be read.")
        print("Next step — " + checks[0]["next_action"])
        return
    if operations:
        print("Automatic checks — " + ("passed" if report["operations_ready"] else "need attention"))
        print("Owner review is separate. Use ./pi doctor --home-baseline --summary.")
    else:
        print("Household checks — " + ("verified for this review" if report["home_baseline_verified"] else "incomplete"))
    problems = [row for row in checks if row["status"] in {"FAIL", "NEEDS_CONFIGURATION"}]
    # Lead with access conflicts, then failed checks, then outstanding setup.
    problems.sort(key=lambda row: (row["status"] != "FAIL", row["id"] not in {"backup.writer", "storage.mounts"},
                                   not (row["status"] == "FAIL" and row["id"].startswith("access.")),
                                   row["module"] == "home-baseline", row["method"] == "manual"))
    for row in checks:
        if row["id"] == "backup.full" and row["status"] == "PASS":
            print("  " + row["evidence"])
    pending = []
    for row in problems:
        if row["method"] == "manual" and row["status"] == "NEEDS_CONFIGURATION":
            pending.append(row["id"].removeprefix("home.").replace("_", " "))
            continue
        label = "Failed" if row["status"] == "FAIL" else "Check needed"
        print(f'  {label} ({row["id"]}) — {row["evidence"]}')
    if pending:
        print("  Owner review due — " + ", ".join(pending))
    if problems:
        print("Next step — " + problems[0]["next_action"])
        print("Use ./pi doctor for individual checks and actions.")
    else:
        print("No outstanding checks in this report.")


def main(argv=None, *, status=False):
    parser = argparse.ArgumentParser(prog="pi status" if status else "pi doctor",
                                     description="Print the doctor report as JSON." if status else __doc__)
    if status:
        parser.add_argument("--json", action="store_true", default=True, help=argparse.SUPPRESS)
    else:
        output = parser.add_mutually_exclusive_group()
        output.add_argument("--json", action="store_true")
        output.add_argument("--summary", action="store_true", help="Show issues and the next action in plain language.")
    review = parser.add_mutually_exclusive_group()
    review.add_argument("--home-baseline", action="store_true", help="Fail while required owner/network observations remain unverified.")
    review.add_argument("--operations", action="store_true", help="Check all services, storage, Engine, backups and private routes independently of the owner review.")
    parser.add_argument("--services", nargs="+", help="Limit runtime checks to named enabled services.")
    parser.add_argument("--wait", type=int, default=0, metavar="SECONDS", help="Retry runtime readiness for up to 300 seconds, in addition to bounded probe duration.")
    parser.add_argument("--evidence", type=Path, default=ROOT / "local/home-evidence.json")
    args = parser.parse_args(argv)
    if args.operations and args.services:
        parser.error("--operations always checks the full selection. Omit --services.")
    if not 0 <= args.wait <= 300:
        parser.error("--wait must be between 0 and 300 seconds")
    checks = []
    services = []
    try:
        env = load_env()
        model = parse_compose_model(run_compose("config", "--format", "json").stdout)
        services = selected_services(model, env, args.services)
        deadline = time.monotonic() + args.wait
        while True:
            checks = collect(env, model, services)
            if successful(checks) or time.monotonic() >= deadline:
                break
            # Missing owner input/configuration will not be repaired by waiting.
            if any(item["status"] == "NEEDS_CONFIGURATION" and item["module"] != "tailscale" for item in checks):
                break
            time.sleep(min(2, max(0, deadline - time.monotonic())))
    except (ConfigError, OSError, ValueError, TypeError, AttributeError, KeyError):
        checks = [check("runtime.configuration", "NEEDS_CONFIGURATION", "Private configuration or the managed Compose model is unavailable.",
                        "Check setup, enabled service names and Docker access using docs/setup.md."),
                  check("home.configuration", "NEEDS_CONFIGURATION", "The household checks need a valid service selection.",
                        "Resolve the setup issue and rerun doctor.", module="home-baseline")]
        operations_ready = None if args.services else False
    else:
        checks.extend(household_observations(model, env))
        operations_ready = None if args.services else successful(checks, True)
        # Some daemons omit the backend. Only the owner can verify effective policy.
        if not args.operations:
            checks.append(firewall_observation())
    if not args.operations:
        checks.extend(home_checks(args.evidence))
    report = {"schema_version": 1, "observed_at": stamp(), "runtime_ready": successful(checks),
              "runtime_scope": "selected-services" if args.services else "desired-selection", "services": services,
              "operations_ready": operations_ready,
              "home_baseline_verified": not args.operations and successful([item for item in checks if item["module"] == "home-baseline"], True),
              "checks": checks}
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    elif args.summary:
        print_summary(report, args.operations)
    else:
        for item in checks:
            print(f'{item["status"]:19} {item["scope"]:8} {item["id"]}: {item["evidence"]}')
            if item["next_action"]:
                print("  Next: " + item["next_action"])
        print("Owner review omitted from automatic checks." if args.operations else
              "Runtime readiness and the dated owner/network baseline are separate results.")
    passed = operations_ready if args.operations else successful(checks, args.home_baseline)
    return 0 if passed else 1


def _load_existing_evidence(path):
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        return {}
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077 or path.stat().st_size > 65536:
        raise ConfigError("Evidence file must be a regular private mode-0600 file.")
    try:
        payload = json.loads(path.read_text())
        if payload.get("schema_version") != 1 or not isinstance(payload.get("checks"), list):
            raise ValueError()
        rows = {}
        for item in payload["checks"]:
            identifier = item.get("id")
            if identifier not in HOME or identifier in rows:
                raise ValueError()
            rows[identifier] = dict(item)
        return rows
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise ConfigError("Existing home-evidence.json is unreadable or invalid; inspect it privately before editing.") from exc


def review_main(argv=None):
    parser = argparse.ArgumentParser(prog="pi review", description="Inspect, record, or renew dated manual baseline observations.")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--record", nargs="+", metavar="ID", help="Record completed manual checks (e.g. router_support accounts).")
    action.add_argument("--renew", action="store_true", help="Renew timestamps on existing PASS checks after re-verifying them.")
    parser.add_argument("--status", choices=("PASS", "FAIL", "NEEDS_CONFIGURATION"), default="PASS")
    parser.add_argument("--evidence", type=Path, default=ROOT / "local/home-evidence.json")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        now = utcnow()
        if not args.record and not args.renew:
            rows = home_checks(args.evidence, now)
            if args.json:
                print(json.dumps({"schema_version": 1, "observed_at": stamp(now), "checks": rows}, indent=2))
                return 0
            for item in rows:
                short = item["id"].removeprefix("home.")
                age_note = "unverified"
                if item["status"] == "PASS" and item.get("observed_at"):
                    when = datetime.fromisoformat(item["observed_at"].replace("Z", "+00:00"))
                    remaining = max(0, 30 - (now - when).days)
                    age_note = f"{remaining}d remaining"
                elif item["status"] == "FAIL":
                    age_note = "failed"
                print(f'{item["status"]:19} {item["scope"]:8} {short:18} ({age_note})')
                if item["next_action"]:
                    print("  Next: " + item["next_action"])
            return 0
        if args.record and (set(args.record) - set(HOME)):
            unknown = ", ".join(sorted(set(args.record) - set(HOME)))
            raise ConfigError(f"Unknown baseline check ID: {unknown}. Valid IDs: {', '.join(HOME)}.")
        reject_root()
        if args.dry_run:
            print(json.dumps({"schema_version": 1, "dry_run": True,
                              "action": "renew" if args.renew else "record",
                              "ids": sorted(set(args.record)) if args.record else None,
                              "status": args.status}))
            return 0
        with command_lock():
            existing = _load_existing_evidence(args.evidence)
            moment = stamp(now)
            if args.renew:
                passing = [key for key, row in existing.items()
                           if row.get("status") == "PASS" and row.get("method") == "manual"
                           and row.get("scope") == HOME[key][0] and row.get("evidence_supplied") is True]
                if not passing:
                    raise ConfigError("No existing PASS observations to renew; record each completed check explicitly with --record.")
                for key in passing:
                    existing[key]["observed_at"] = moment
                updated_ids = sorted(passing)
            else:
                for key in dict.fromkeys(args.record):
                    existing[key] = {
                        "id": key, "scope": HOME[key][0], "status": args.status,
                        "method": "manual", "observed_at": moment, "evidence_supplied": True,
                    }
                updated_ids = sorted(set(args.record))
            ordered = [existing[key] for key in HOME if key in existing]
            atomic_write(args.evidence, json.dumps({"schema_version": 1, "checks": ordered}, indent=2) + "\n")
        payload = {"schema_version": 1, "updated": updated_ids, "status": "PASS" if args.renew else args.status, "observed_at": moment}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Recorded {len(updated_ids)} manual baseline observation(s) in mode-0600 evidence file.")
        return 0
    except (ConfigError, OSError) as exc:
        print(str(exc) if isinstance(exc, ConfigError) else "Review evidence update failed; check local permissions.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
