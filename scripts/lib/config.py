"""Shared paths, literal dotenv parsing, private writes, and argv-only Docker calls."""

import os
from contextlib import contextmanager
import fcntl
from functools import lru_cache
from pathlib import Path
import re
import stat
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class ConfigError(RuntimeError):
    """An actionable error safe to display without configuration values."""


def reject_root():
    if os.geteuid() == 0:
        raise ConfigError("Run as the account that owns this checkout, not root. Use PI_DOCKER_SUDO=1 only for Docker access.")


def load_env(path=None, required=True):
    """Read single-line Compose dotenv values as data; never execute contents.

    Quoted values and comments work. Multiline values and duplicate keys are
    rejected with redacted line numbers. This parser never rewrites the file.
    """
    path = Path(path) if path is not None else ROOT / ".env"
    if not path.exists():
        if required:
            raise ConfigError("Missing .env. Run ./setup.sh configure --project-name NAME; use the installed project's exact name when migrating.")
        return {}
    result = {}
    for number, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
        if not match:
            raise ConfigError(f"Unsupported .env syntax at line {number}; use one KEY=value per line.")
        key, value = match.groups()
        if key in result:
            raise ConfigError(f"Duplicate .env key at line {number}; resolve duplicates before proceeding.")
        if "$" in value and not value.startswith("'"):
            raise ConfigError(f"Interpolation is unsupported at .env line {number}; single quote literal dollar signs before retrying.")
        if value.startswith(("'", '"')):
            quote = value[0]
            close = 1
            escaped = False
            while close < len(value):
                if value[close] == quote and not escaped:
                    break
                escaped = quote == '"' and value[close] == "\\" and not escaped
                close += 1
            if close == len(value) or (value[close + 1:].strip() and not value[close + 1:].lstrip().startswith("#")):
                raise ConfigError(f"Unsupported quoted .env value at line {number}; use a single line.")
            value = value[1:close]
            if quote == '"':
                value = re.sub(r'\\([nrt"\\])', lambda m: {"n": "\n", "r": "\r", "t": "\t"}.get(m[1], m[1]), value)
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        result[key] = value
    return result


def atomic_write(path, content, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content.encode() if isinstance(content, str) else content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@lru_cache(maxsize=1)
def _local_endpoint(prefix, home, config_dir, path):
    """Resolve the CLI's saved context once per runner, then pin each call to that socket."""
    # Context inspection reads local CLI metadata only. Never send a probe to a
    # remote daemon or silently replace a selected remote target with this host.
    env = {"HOME": home, "PATH": path}
    if config_dir:
        env["DOCKER_CONFIG"] = config_dir
    result = subprocess.run([*prefix, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                            env=env, cwd=ROOT, capture_output=True, text=True, timeout=10)
    if result.returncode:
        raise ConfigError("Cannot inspect the Docker context. Verify local Docker access on this host.")
    return result.stdout.strip()


def _run_docker(args, *, stdout, check, timeout):
    prefix = ["sudo", "-n", "docker"] if os.environ.get("PI_DOCKER_SUDO") == "1" else ["docker"]
    child_env = os.environ.copy()
    if child_env.get("DOCKER_CONTEXT") not in (None, "", "default"):
        raise ConfigError("Unset DOCKER_CONTEXT and verify the local Docker socket on the intended host.")
    host = child_env.pop("DOCKER_HOST", "")
    if child_env.pop("DOCKER_CONTEXT", "") == "default":
        if host:
            raise ConfigError("Both DOCKER_CONTEXT and DOCKER_HOST are set. Select one local Docker target.")
        host = "unix:///var/run/docker.sock"
    for key in ("COMPOSE_FILE", "COMPOSE_PROFILES", "COMPOSE_PROJECT_NAME", "COMPOSE_ENV_FILES"):
        child_env.pop(key, None)
    # Compose normally gives the shell precedence over --env-file. The private
    # checkout configuration is authoritative for this command layer.
    private = load_env(required=False)
    if private.keys() & {"DOCKER_HOST", "DOCKER_CONTEXT"}:
        raise ConfigError("Remove Docker target overrides from the checkout configuration.")
    for key in private:
        child_env.pop(key, None)
    try:
        if not host:
            host = _local_endpoint(tuple(prefix), child_env.get("HOME", ""), child_env.get("DOCKER_CONFIG"),
                                   child_env.get("PATH", os.defpath))
        if not re.fullmatch(r"unix:///[^/\s?#][^\s?#]*", host):
            raise ConfigError("Managed Docker commands require a local Unix socket. Check the active context and DOCKER_HOST.")
        completed = subprocess.run([*prefix, "--host", host, *map(str, args)], cwd=ROOT,
                                   stdout=stdout, stderr=subprocess.PIPE, text=stdout == subprocess.PIPE,
                                   check=False, env=child_env, timeout=timeout)
    except FileNotFoundError as exc:
        raise ConfigError("Docker (or selected sudo runner) is unavailable. See ./setup.sh install-deps.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ConfigError("Docker command timed out; inspect daemon readiness and retry. Private output was suppressed.") from exc
    if check and completed.returncode:
        # Docker errors can include interpolated credentials. Do not echo them.
        raise ConfigError("Docker command failed. Check daemon access, Compose configuration, and private local logs.")
    return completed


def docker(*args, capture=True, check=True, timeout=60):
    if not capture:
        raise ConfigError("Managed Docker calls must capture output to protect private diagnostics.")
    return _run_docker(args, stdout=subprocess.PIPE, check=check, timeout=timeout)


def docker_stream(*args, stdout, timeout):
    """Stream binary archive data only to a private, already opened file."""
    try:
        mode = os.fstat(stdout.fileno()).st_mode
    except (AttributeError, OSError, ValueError) as exc:
        raise ConfigError("Docker archive output needs an open private file.") from exc
    if not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o600:
        raise ConfigError("Docker archive output needs a regular file with mode 0600.")
    return _run_docker(args, stdout=stdout, check=True, timeout=timeout)


def compose_args(env_file=None, project_name=None, files=None):
    if os.environ.get("COMPOSE_FILE") or os.environ.get("COMPOSE_PROFILES"):
        raise ConfigError("Unset COMPOSE_FILE and COMPOSE_PROFILES; managed commands use the checkout selection only.")
    env_file = Path(env_file) if env_file else ROOT / ".env"
    if project_name is None:
        project_name = load_env(env_file).get("COMPOSE_PROJECT_NAME", "")
    if not PROJECT_RE.fullmatch(project_name):
        raise ConfigError("COMPOSE_PROJECT_NAME is missing or invalid. Inventory the installed name before configuring; never guess during migration.")
    result = ["compose", "--project-directory", str(ROOT), "--env-file", str(env_file),
              "--project-name", project_name]
    if files is None:
        if env_file == ROOT / ".env":
            from modules import compose_files
            files = compose_files()
        else:
            files = [ROOT / "docker-compose.yaml"]
    for path in files:
        result.extend(["-f", str(path)])
    return result


def run_compose(*args, capture=True, check=True, files=None, timeout=60):
    return docker(*compose_args(files=files), *args, capture=capture, check=check, timeout=timeout)


@contextmanager
def command_lock():
    """Serialize mutating commands without executing a shell; no stale PID lock."""
    directory = ROOT / ".context"
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / "setup.lock"
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ConfigError("Another home-pi configuration operation is running. Retry when it finishes.") from exc
        yield
    finally:
        os.close(descriptor)
