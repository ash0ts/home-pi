"""Identify groups whose data might already have been opened by an update."""
from datetime import datetime
import json
import re

from lib.config import ConfigError, PROJECT_RE
from lib.recovery import SERVICE_RE, SNAPSHOT_RE, private_file, validate_revisions

# The stopped legacy Media migration adds both containers in one operation.
NEW_MEDIA_SERVICES = frozenset({'anime-bridge', 'anime-gateway'})


def has_installation_records(root):
    """Do not mistake an empty Docker inventory for a blank installation."""
    local = root / 'local'
    markers = ('current-deployment.json', 'last-update.json', 'update-history', 'routes-owned.json',
               'access-enrollment.json', 'last-full-backup.json', 'last-backup.json', 'backup-writer.json',
               'backup-stage', 'watchtower-retirement.json')
    return local.is_symlink() or any((local / name).is_symlink() or (local / name).exists() for name in markers)


def _event_time(value):
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError()
    return stamp


def _legacy_pending(local, services):
    """Reconciliation wrote a new history file and kept the original start time."""
    history = local / 'update-history'
    paths = []
    if history.is_symlink():
        raise ValueError()
    if history.exists():
        paths.extend(path for path in history.iterdir() if path.suffix == '.json')
    last = local / 'last-update.json'
    if last.exists() or last.is_symlink():
        paths.append(last)
    pending, completed, installed = {}, {}, {}
    for path in paths:
        private_file(path, 'Previous update record')
        row = json.loads(path.read_bytes())
        if row['phase'] in ('validated', 'backup', 'pull'):
            continue  # No candidate code could have started in these phases.
        if row['schema_version'] != 1 or row['operation'] != 'update':
            raise ValueError()
        # The random filename suffix and filesystem times cannot order events.
        # A retry gets a new start and snapshot, even at the same commit.
        attempt = json.dumps([row[key] for key in (
            'project', 'started_at', 'source_commit', 'services', 'snapshot_id',
            'previous_source_commits', 'previous_images')], sort_keys=True)
        observed = _event_time(row['observed_at'])
        if row['phase'] == 'complete' and row['status'] == 'PASS':
            finished = _event_time(row['completed_at'])
            if finished > observed:
                continue
            completed[attempt] = max(finished, completed.get(attempt, finished))
            # Old builds wrote the installed marker before recording success.
            # A stale or missing marker cannot establish a rollback revision.
            for name in row['services']:
                if services.get(name, {}).get('source_commit') == row['source_commit']:
                    key = row['project'], name
                    installed[key] = max(finished, installed.get(key, finished))
        elif row['phase'] in ('recreate', 'readiness') and row['status'] in ('FAIL', 'NEEDS_CONFIGURATION'):
            if attempt not in pending or pending[attempt][0] < observed:
                pending[attempt] = observed, row
        else:
            raise ValueError()
    unresolved = []
    for attempt, (observed, row) in pending.items():
        finish = completed.get(attempt)
        if (not finish or finish <= observed
                or any(installed.get((row['project'], name), observed) < finish for name in row['services'])):
            unresolved.append(row)
    return unresolved


def pending_updates(local, deployment, project=None):
    """Read the atomic group list, or reconstruct unresolved older operations."""
    try:
        groups = deployment['pending'] if 'pending' in deployment else _legacy_pending(local, deployment['services'])
        if not isinstance(groups, list):
            raise ValueError()
        occupied = set()
        for row in groups:
            names = row['services']
            if (type(row['schema_version']) is not int or row['schema_version'] != 1 or row['operation'] != 'update'
                    or row['phase'] not in ('recreate', 'readiness')
                    or row['status'] not in ('FAIL', 'NEEDS_CONFIGURATION')
                    or not PROJECT_RE.fullmatch(row['project']) or (project and row['project'] != project)
                    or not re.fullmatch('[0-9a-f]{40}', row['source_commit'])
                    or not SNAPSHOT_RE.fullmatch(row['snapshot_id'])
                    or not isinstance(names, list) or not names
                    or not all(SERVICE_RE.fullmatch(name) for name in names)
                    or len(set(names)) != len(names) or occupied.intersection(names)):
                raise ValueError()
            validate_revisions(row['previous_source_commits'], names)
            images = row['previous_images']
            if (not isinstance(images, dict) or not images or images.keys() != row['previous_source_commits'].keys()
                    or set(names) - images.keys() not in (set(), NEW_MEDIA_SERVICES)):
                raise ValueError()
            for image in images.values():
                if (not isinstance(image['image_id'], str) or not image['image_id']
                        or not isinstance(image['reference'], str) or not image['reference']
                        or not isinstance(image['repo_digests'], list)
                        or (image.get('container_id') is not None and not re.fullmatch('[0-9a-f]{64}', image['container_id']))):
                    raise ValueError()
                if image.get('releases') is not None:
                    for release in image['releases'].values():
                        if not SNAPSHOT_RE.fullmatch(release):
                            raise ValueError()
            occupied.update(names)
        return groups
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        raise ConfigError('Cannot verify pending updates. Preserve the private deployment records and review docs/updates.md.') from None


def recovery_marker(local, original):
    """Retain unresolved legacy groups in the encrypted copy without archiving the entire history."""
    history = local / 'update-history'
    if not history.exists() and not history.is_symlink():
        return original  # A last-update record alone is already part of the archive.
    try:
        deployment = json.loads(original) if original is not None else {'schema_version': 1, 'services': {}}
        if 'pending' in deployment:
            return original
        groups = pending_updates(local, deployment)
        # Even an empty result matters when a crash left last-update one write behind history.
        return (json.dumps({**deployment, 'pending': groups}, indent=2) + '\n').encode()
    except (ValueError, TypeError):
        raise ConfigError('Cannot verify legacy deployment records for recovery. Preserve them and review docs/updates.md.') from None
