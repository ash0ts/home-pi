#!/usr/bin/env python3
"""Generate private configuration without running Docker or installing packages."""

import argparse
import base64
import binascii
import json
import os
from pathlib import Path
import re
import secrets
import sys

from lib.config import ConfigError, PROJECT_RE, ROOT, atomic_write, command_lock, load_env, reject_root
from lib.deployment import has_installation_records

TZ_RE = re.compile(r"^(?:UTC|Etc/[A-Za-z0-9_+-]+|[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)+)$")


def detect_timezone():
    for candidate in (Path("/etc/timezone"),):
        try:
            if candidate.is_file() and not candidate.is_symlink():
                zone = candidate.read_text(encoding="utf-8").strip()
                if TZ_RE.fullmatch(zone) and ".." not in Path(zone).parts:
                    return zone
        except OSError:
            pass
    try:
        target = os.readlink("/etc/localtime")
        if "zoneinfo/" in target:
            zone = target.split("zoneinfo/", 1)[1].strip("/")
            if TZ_RE.fullmatch(zone) and ".." not in Path(zone).parts:
                return zone
    except OSError:
        pass
    return "America/New_York"


def valid_app_key(value):
    try:
        return value.startswith("base64:") and len(base64.b64decode(value[7:], validate=True)) == 32
    except (ValueError, binascii.Error):
        return False


def retained_state(relative):
    """Treat an ambiguous path like existing data. Never create or repair it here."""
    path = ROOT / relative
    try:
        if path.is_symlink() or path.parent.is_symlink():
            return True
        return next(path.iterdir(), None) is not None
    except FileNotFoundError:
        return False
    except OSError:
        return True


def known_speedtest():
    """A missing disk must not turn a previous install into a fresh key."""
    if retained_state("speedtest-tracker/config"):
        return True
    for name, field, identity in (("selection.json", "modules", "diagnostics"),
                                  ("current-deployment.json", "services", "speedtest-tracker"),
                                  ("last-full-backup.json", "services", "speedtest-tracker")):
        path = ROOT / "local" / name
        try:
            if path.is_symlink() or path.parent.is_symlink():
                return True
            values = json.loads(path.read_bytes())[field]
            if not isinstance(values, (list, dict)) or identity in values:
                return True
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            return True
    return False


def _configure(project_name=None, dry_run=False, *, new_password=None):
    reject_root()
    path = ROOT / ".env"
    if path.is_symlink():
        raise ConfigError(".env must be a regular private file, not a symbolic link.")
    is_new = not path.exists()
    existing = load_env(required=False, repair_permissions=True)
    recorded = existing.get("COMPOSE_PROJECT_NAME")
    if recorded and project_name and recorded != project_name:
        raise ConfigError("Refusing to change the installed Compose project name. A project/volume migration requires a separate reviewed procedure.")
    project_name = recorded or project_name
    if not project_name or not PROJECT_RE.fullmatch(project_name):
        raise ConfigError("Supply --project-name NAME. For an existing installation, inspect its Compose project label first; do not infer it from this checkout.")
    app_key = existing.get("SPEEDTEST_APP_KEY")
    if app_key is None and known_speedtest():
        raise ConfigError("Found Speedtest state without SPEEDTEST_APP_KEY. Recover the original key or follow the documented encryption-key migration before configuring.")
    if app_key is not None and not valid_app_key(app_key):
        raise ConfigError("Existing SPEEDTEST_APP_KEY is invalid; it was preserved. Stop Speedtest, back up its config/database, and follow its documented encryption-key migration before retrying.")
    for key, directory in (("PIHOLE_PASSWORD", "pihole/etc-pihole"), ("WEBTOP_PASSWORD", "webtop/config")):
        if key not in existing and retained_state(directory):
            raise ConfigError(f"Found application state without {key}. Recover the existing private configuration before retrying.")
        if key in existing and not existing[key]:
            raise ConfigError(f"Existing {key} is empty; set it privately before retrying. No values were changed.")
    if is_new and (any(retained_state(p) for p in ("tailscale/var-lib", "homer/assets", "uptime-kuma/data",
                                                  "home-assistant/config", "syncthing", "freshrss", "pihole/etc-dnsmasq.d",
                                                  "torrserver/config", "anime/data"))
                   or has_installation_records(ROOT)):
        raise ConfigError("Found existing deployment data without .env. Recover the original private configuration and follow docs/setup.md for existing installations.")
    if new_password is not None and (not is_new or not re.fullmatch(r"[a-zA-Z0-9._-]{20,64}", new_password)):
        raise ConfigError("Set a new Pi-hole password only on a blank installation. Use 20–64 letters, digits, dots, underscores or dashes.")
    defaults = {
        "COMPOSE_PROJECT_NAME": project_name,
        "TZ": detect_timezone(), "PUID": str(os.getuid()), "PGID": str(os.getgid()),
        "PIHOLE_PASSWORD": new_password or secrets.token_hex(24), "PIHOLE_HOSTNAME": "pi-hole",
        "PIHOLE_DOMAIN": "home.arpa", "PIHOLE_DNS": "1.1.1.1;1.0.0.1", "TS_AUTHKEY": "",
        "PIHOLE_LISTENING_MODE": "local", "ACK_REMOTE_DNS": "no",
        "SPEEDTEST_APP_KEY": "base64:" + base64.b64encode(secrets.token_bytes(32)).decode(),
        "SPEEDTEST_APP_URL": "http://localhost:8765", "NETDATA_HOSTNAME": "pi-netdata",
        "WEBTOP_USER": "user", "WEBTOP_PASSWORD": secrets.token_hex(24),
    }
    missing = {key: value for key, value in defaults.items() if key not in existing}
    if dry_run:
        print(f"Dry run: would {'update' if path.exists() else 'create'} private .env; {len(missing)} missing settings. No writes or external commands.")
        return
    original = path.read_bytes() if path.exists() else b"# Private home-pi configuration. Never commit or print this file.\n"
    if missing:
        separator = b"" if not original or original.endswith(b"\n") else b"\n"
        additions = "".join(f"{key}={value}\n" for key, value in missing.items()).encode()
        atomic_write(path, original + separator + additions)
    elif path.stat().st_mode & 0o7777 != 0o600:
        atomic_write(path, original)
    if is_new:
        from lib.selection import initialize
        initialize(preset="standard")
    print("Private configuration ready (mode 0600); existing values preserved. No services started.")


def configure(project_name=None, dry_run=False, *, new_password=None):
    reject_root()
    if dry_run:
        return _configure(project_name, dry_run=True)
    with command_lock():
        return _configure(project_name, new_password=new_password)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-name")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        configure(args.project_name, args.dry_run)
    except (ConfigError, OSError) as exc:
        print(f"Configure failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
