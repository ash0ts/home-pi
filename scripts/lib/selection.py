"""Initialize explicit desired state from a preset or installed project labels."""
import json
from lib.config import ROOT, PROJECT_RE, ConfigError, atomic_write, docker, load_env


def selected():
    from modules import selected as read_selection
    return read_selection()


def initialize(preset=None, existing=False, dry_run=False):
    from modules import CORE, catalog, resolve
    path = ROOT / 'local' / 'selection.json'
    if path.is_symlink():
        raise ConfigError('Private module selection cannot be a symbolic link.')
    current = selected() if path.exists() else None
    if current is not None and not existing:
        return current
    entries = catalog()
    if existing:
        if dry_run:
            raise ConfigError('Existing inventory requires a live read. No Docker calls or writes in dry run.')
        project = load_env().get('COMPOSE_PROJECT_NAME', '')
        if not PROJECT_RE.fullmatch(project):
            raise ConfigError('Inventory the installed Compose project name before importing services.')
        labels = docker('ps', '-a', '--filter', f'label=com.docker.compose.project={project}',
                        '--format', '{{.Label "com.docker.compose.service"}}').stdout.splitlines()
        rows = set(labels)
        if not rows:
            raise ConfigError('No existing project containers found. Verify project identity before choosing a new-install preset.')
        known = set(CORE + ['watchtower'] + [service for entry in entries.values() for service in entry['services']])
        if rows - known:
            raise ConfigError('Existing project contains unrecognized services. Review its private inventory before selecting modules.')
        if len(rows) != len(labels):
            raise ConfigError('Duplicate installed service identities. Inspect project containers before importing.')
        values = []
        for name, entry in entries.items():
            deployed = set(entry['services']) & rows
            if deployed:
                if deployed != set(entry['services']):
                    raise ConfigError('An installed module has a partial service set. Review the migration explicitly instead of silently enabling additional services.')
                values.append(name)
        if set(CORE) - rows:
            raise ConfigError('Missing core services in the installed project. Check the project name and recover the original inventory first.')
        resolved = resolve(values)
        if set(resolved) != set(values):
            raise ConfigError('Installed services are missing a new declared module dependency; review migration before expanding the deployment.')
        if current is not None:
            if set(current) != set(resolved):
                raise ConfigError('Installed services differ from the saved selection. Review the inventory including stopped modules. The selection was preserved.')
            return current
    elif preset in ('standard', 'core'):
        values = resolve(['health'] if preset == 'standard' else [])
    else:
        raise ConfigError('Choose --existing for migration or an explicit --preset standard/core for a new installation.')
    if not dry_run:
        atomic_write(path, json.dumps({'schema_version': 1, 'modules': sorted(values)}, indent=2) + '\n')
    return sorted(values)
