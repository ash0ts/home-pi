#!/usr/bin/env python3
"""Explicit configuration, validation, dependency, and startup stages."""

import argparse
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

from configure import configure
from service_config import check_docker_versions, validate_services, check_ownership, prepare_bind_directories
from lib.config import ConfigError, ROOT, command_lock, docker, load_env, reject_root, run_compose


def platform_check():
    if platform.system() != "Linux" or platform.machine() not in ("aarch64", "arm64"):
        raise ConfigError("Live setup requires a 64-bit ARM Linux host. Configuration and static validation may run on a workstation.")


def preflight():
    platform_check()
    for name in ("docker", "curl", "openssl", "ss", "dig"):
        if not shutil.which(name):
            raise ConfigError(f"Missing dependency: {name}. Run the explicit install-deps stage or install it for your OS.")
    env = load_env()
    if (ROOT / ".env").stat().st_mode & 0o077:
        raise ConfigError(".env must be mode 0600. Run ./setup.sh configure to repair private file permissions.")
    check_docker_versions()
    from modules import selected, validate as validate_modules
    model = validate_modules(selected())
    validate_services(env, model["services"])
    from access import validate_access
    validate_access(model, env)
    check_ownership(env, model["services"])
    if any(service.get("network_mode") == "host" and "tailscale" in name for name, service in model["services"].items()):
        if not Path("/dev/net/tun").exists():
            raise ConfigError("/dev/net/tun is missing. Configure the host TUN device before starting Tailscale.")
    disk = shutil.disk_usage(ROOT)
    if disk.free < max(2 * 1024**3, disk.total * 0.20):
        raise ConfigError("Data filesystem has less than 20% or 2 GiB free. Free space safely before startup.")
    # Even stopped containers may hold the only mapping to an older image and
    # database. Initial startup must not become an unreviewed migration.
    project = env["COMPOSE_PROJECT_NAME"]
    if docker("ps", "--all", "--quiet", "--filter", f"label=com.docker.compose.project={project}").stdout.strip():
        raise ConfigError("This project already has containers. Follow docs/setup.md for existing installations. Initial startup will not replace running or stopped services.")
    expected = {(int(port["published"]), port.get("protocol", "tcp"))
                for service in model["services"].values() for port in service.get("ports", []) if port.get("published")}
    if model["services"].get("pihole", {}).get("network_mode") == "host":
        expected.update({(53, "tcp"), (53, "udp"), (8081, "tcp")})
    if model["services"].get("tailscale", {}).get("network_mode") == "host":
        expected.add((9002, "tcp"))
    observed = subprocess.run(["ss", "-H", "-lntu"], capture_output=True, text=True, check=True)
    conflicts = set()
    for line in observed.stdout.splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        match = re.search(r":(\d+)$", fields[4])
        if match and (int(match[1]), fields[0]) in expected:
            conflicts.add(f"{fields[0]}/{match[1]}")
    if conflicts:
        raise ConfigError("Ports already listening: " + ", ".join(sorted(conflicts)) + ". Identify their owners before starting; no listeners were changed.")

    return model, env


def install_deps():
    platform_check()
    if not Path("/etc/debian_version").exists() or not shutil.which("apt-get"):
        raise ConfigError("Automatic dependency installation supports Debian-family ARM64 Linux only. Follow your OS and Docker installation documentation.")
    if not shutil.which("sudo"):
        raise ConfigError("sudo is required for the explicit dependency installation stage.")
    # Use configured OS repositories. Docker's repository must already be set up
    # by the owner if docker-ce-cli/docker-compose-plugin are not available.
    commands = [["sudo", "apt-get", "update"],
                ["sudo", "apt-get", "install", "-y", "curl", "openssl", "python3", "iproute2", "bind9-dnsutils", "restic", "shellcheck"]]
    for command in commands:
        subprocess.run(command, check=True)
    if not shutil.which("docker"):
        raise ConfigError("Base dependencies installed. Install Docker Engine and Compose v2 using the official Debian guide linked in ReadMe.md, then retry validation.")
    docker("compose", "version")
    print("Base dependencies and Compose are available. No VPN installed or services started.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("configure", "validate", "start", "install-deps"))
    parser.add_argument("--project-name")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "configure":
            configure(args.project_name, args.dry_run)
            return 0
        if args.project_name:
            raise ConfigError("--project-name belongs to configure; startup always uses the persisted project identity.")
        if args.dry_run:
            print(f"Dry run: would run {args.command}. No installs, starts, writes, locks, or external commands.")
            return 0
        if args.command == "validate":
            from validate import validate
            return validate()
        reject_root()
        with command_lock():
            if args.command == "install-deps":
                install_deps()
            elif args.command == "start":
                model, env = preflight()
                prepare_bind_directories(model, env)
                run_compose("up", "-d", "--pull", "never", "--wait", "--wait-timeout", "120", timeout=150)
                if model.get("services") and env.get("COMPOSE_PROJECT_NAME"):
                    from update import record_clean_deployment
                    record_clean_deployment(model, sorted(model["services"]), env["COMPOSE_PROJECT_NAME"])
                result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/doctor.py"), "--summary", "--wait", "120"], check=False)
                if result.returncode:
                    print("Services started. Readiness checks still need attention. Leave the services running.\n"
                          "For pending DNS checks, set the probe address and blocking test in docs/diagnostics.md.\n"
                          "For pending Tailscale enrollment, follow docs/access.md.\n"
                          "After fixing the reported items, run ./pi doctor --summary instead of repeating startup.", file=sys.stderr)
                    return 1
                print("Selected services started using local images. Run doctor and complete the live network checks before relying on them.")
    except (ConfigError, OSError, subprocess.SubprocessError, ValueError) as exc:
        if isinstance(exc, ConfigError):
            print(f"Setup failed: {exc}", file=sys.stderr)
        else:
            print("Setup failed during a local preflight or dependency command; no diagnostic configuration was printed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
