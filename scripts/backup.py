#!/usr/bin/env python3
"""Stop selected writers briefly, archive exact mounts, and encrypt with restic."""
import argparse
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import time

from lib.config import (ROOT, PROJECT_RE, ConfigError, atomic_write, command_lock, docker,
                        docker_stream, load_env, reject_root, run_compose)
from lib.recovery import (FULL_BACKUP_MARKER, SERVICE_RE, SNAPSHOT_RE, WRITER_MARKER,
                          archive_members, digest, now, repository_environment, restic,
                          core_state_policy, policies_by_target, validate_revisions)
from modules import SYSTEM_BINDS, validate_storage
from service_config import active_file_secrets

PRIVATE_CONFIG = ('.env', 'local/selection.json', 'local/routes-owned.json',
                  'local/backup.env', 'local/notify.env', 'local/home-network.md',
                  'local/access-enrollment.json', 'local/storage.json',
                  'local/current-deployment.json', 'local/home-evidence.json',
                  'local/last-update.json', 'local/watchtower-retirement.json')
INSPECT = ('{"id":{{json .Id}},"running":{{json .State.Running}},'
           '"image_id":{{json .Image}},"image_reference":{{json .Config.Image}},'
           '"project":{{json (index .Config.Labels "com.docker.compose.project")}},'
           '"service":{{json (index .Config.Labels "com.docker.compose.service")}},'
           '"mounts":{{json .Mounts}}}')


def compose_model():
    return json.loads(run_compose('config', '--format', 'json').stdout)


def state_policy():
    policies = core_state_policy(ROOT)
    from modules import metadata_for_services
    for service, metadata in metadata_for_services().items():
        if service in policies:
            raise ConfigError('Duplicate state policy between core and selected module.')
        policies[service] = [
            {**{key: val for key, val in row.items() if key != 'service'},
             **({'exclude': True} if row['kind'] == 'cache' and row.get('reason') else {})}
            for row in metadata['state']
        ]
    return policies


def inventory(model, services, project, policies):
    result = []
    for service in services:
        if not SERVICE_RE.fullmatch(service) or service not in model['services']:
            raise ConfigError('Selected backup service is not in the managed Compose model.')
        if service not in policies:
            raise ConfigError('Selected service lacks an explicit backup state policy.')
        ids = docker('ps', '--all', '--filter', 'label=com.docker.compose.project=' + project,
                     '--filter', 'label=com.docker.compose.service=' + service,
                     '--format', '{{.ID}}').stdout.split()
        if len(ids) != 1:
            raise ConfigError('Backup requires exactly one existing container for each selected service; inventory and resolve missing/duplicate containers first.')
        details = json.loads(docker('inspect', '--format', INSPECT, ids[0]).stdout)
        if (not isinstance(details, dict) or details.get('project') != project or details.get('service') != service
                or not isinstance(details.get('id'), str) or not re.fullmatch(r'[0-9a-f]{64}', details['id'])
                or not details['id'].startswith(ids[0]) or type(details.get('running')) is not bool):
            raise ConfigError('Container ownership changed during backup inventory.')
        policy_by_target = policies_by_target(policies[service])
        declared = {mount['target']: mount for mount in model['services'][service].get('volumes', [])}
        mounts = []
        actual_targets = set()
        for actual in details['mounts']:
            target = actual.get('Destination', '')
            if not actual.get('RW'):
                continue
            if (actual.get('Source'), target) in SYSTEM_BINDS:
                continue
            if actual.get('Type') not in {'bind', 'volume'}:
                raise ConfigError('A writable container mount has no supported backup adapter.')
            if target not in declared or target not in policy_by_target:
                raise ConfigError('Unclassified writable persistent mount found; add its state policy before backup.')
            expected = declared[target]
            if expected.get('read_only') or expected.get('type') != actual['Type']:
                raise ConfigError('Running mounts differ from the Compose model; reconcile without replacing data.')
            if actual['Type'] == 'bind':
                if Path(expected['source']).resolve() != Path(actual['Source']).resolve():
                    raise ConfigError('Running bind source differs from the configured path; inventory the installed state first.')
                if not Path(actual['Source']).exists():
                    raise ConfigError('A state bind source is absent. Verify storage and the installed data before backup.')
            else:
                volume_key = expected.get('source')
                volume = model.get('volumes', {}).get(volume_key, {})
                expected_name = volume.get('name') or project + '_' + str(volume_key)
                if actual.get('Name') != expected_name:
                    raise ConfigError('Running named-volume identity differs from the configured project; migration is required.')
            actual_targets.add(target)
            mounts.append({**policy_by_target[target], 'type': actual['Type'],
                           'source': actual['Source'], 'volume_name': actual.get('Name')})
        if set(policy_by_target) - actual_targets:
            raise ConfigError('A declared state mount is missing or read-only in the installed container; resolve inventory before backup.')
        digests = json.loads(docker('image', 'inspect', '--format', '{{json .RepoDigests}}', details['image_id']).stdout or '[]')
        result.append({'service': service, 'container_id': details['id'],
                       'was_running': details['running'], 'image_id': details['image_id'],
                       'image_reference': details['image_reference'], 'repo_digests': digests or [],
                       'mounts': mounts})
    return result


def copy_archive(container, target, archive):
    with archive.open('xb') as output:
        os.fchmod(output.fileno(), 0o600)
        docker_stream('cp', '-a', container + ':' + target.rstrip('/') + '/.', '-',
                      stdout=output, timeout=1800)
    if archive.stat().st_size < 512:
        raise ConfigError('Docker returned an invalid empty archive.')


def copy_private_config(stage, model=None, services=None):
    files = []
    for relative in PRIVATE_CONFIG:
        source = ROOT / relative
        if not source.exists() and not source.is_symlink():
            if relative == '.env':
                raise ConfigError('The private .env configuration is required for recovery.')
            continue
        if not stat.S_ISREG(source.lstat().st_mode):
            raise ConfigError('Recovery configuration must use regular files, not symlinks.')
        target = stage / 'config' / relative
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        atomic_write(target, source.read_bytes(), 0o600)
        files.append({'path': str(target.relative_to(stage)), 'sha256': digest(target)})
    for index, (name, source) in enumerate(active_file_secrets(model or {}, services).items()):
        # Numeric quarantine paths never reuse an external source path. The
        # encrypted manifest records that path only for deliberate later recovery.
        target = stage / 'config' / 'compose-secrets' / str(index)
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        atomic_write(target, source.read_bytes(), 0o600)
        files.append({'path': str(target.relative_to(stage)), 'sha256': digest(target),
                      'compose_secret': name, 'source_path': str(source)})
    return files


def source_commit():
    result = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def installed_revisions(stage, records, previous):
    services = {record['service'] for record in records}
    if previous is not None:
        validate_revisions(previous, services)
        if set(previous) != services:
            raise ConfigError('A pre-update backup requires an installed revision for each selected service.')
        return previous
    marker = stage / 'config/local/current-deployment.json'
    if not marker.exists():
        return {}
    # A routine backup should preserve data even if the recorded deployment
    # has drifted. Only attribute a revision when the image identity agrees.
    try:
        deployment = json.loads(marker.read_bytes())
        if deployment.get('schema_version') != 1:
            return {}
        revisions = {}
        for record in records:
            name = record['service']
            row = deployment['services'].get(name)
            if row and row.get('image_id') == record['image_id']:
                revisions[name] = row['source_commit']
        validate_revisions(revisions, services)
        return revisions
    except (ConfigError, KeyError, AttributeError, TypeError, ValueError):
        return {}


def wait_for_writer(identifier, timeout=120):
    """Check the original container, independent of candidate settings or enrollment."""
    template = '[{{json .Id}},{{json .State.Status}},{{with index .State "Health"}}{{json .Status}}{{else}}"none"{{end}}]'
    deadline = time.monotonic() + timeout
    previously_running = False
    while time.monotonic() < deadline:
        actual, state, health = json.loads(docker('inspect', '--format', template, identifier, timeout=10).stdout)
        if actual != identifier:
            raise ConfigError('Container identity changed during restart.')
        # With no native healthcheck, require two consecutive running samples.
        running = state == 'running'
        if running and (health == 'healthy' or (health == 'none' and previously_running)):
            return
        previously_running = running and health == 'none'
        time.sleep(2)
    raise ConfigError('The original writer did not recover within the readiness window.')


@contextmanager
def paused_writer(record, project):
    """Defer cancellation during stop and recovery. Abort long archive copies promptly."""
    marker = ROOT / WRITER_MARKER
    identifier = record['container_id']
    pending = {'schema_version': 1, 'project': project, 'service': record['service'],
               'container_id': identifier, 'was_running': True, 'observed_at': now()}
    cancelled = copying = False
    message = 'Backup interrupted. No successful backup was recorded.'

    def cancel(signum, frame):
        nonlocal cancelled
        if not cancelled:
            cancelled = True
            if copying:
                raise ConfigError(message)

    handlers = {}
    try:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            handlers[sig] = signal.signal(sig, cancel)
        atomic_write(marker, json.dumps(pending, indent=2) + '\n')
        if cancelled:
            marker.unlink()
            raise ConfigError(message)
        try:
            docker('stop', '--time', '30', identifier, timeout=90)
            try:
                copying = True
                if cancelled:
                    raise ConfigError(message)
                yield
            finally:
                copying = False
        finally:
            # A stop can time out after taking effect. Recover only this writer.
            try:
                docker('start', identifier, timeout=90)
                wait_for_writer(identifier)
                marker.unlink()
            except Exception:
                raise ConfigError('Writer recovery could not be verified. Check local/backup-writer.json and docs/recovery.md before retrying.') from None
        if cancelled:
            raise ConfigError(message)
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def create_backup(services=None, allow_dns_interruption=False, allow_local_repository=False, *,
                  previous_source_commits=None):
    writer = ROOT / WRITER_MARKER
    if writer.parent.is_symlink() or writer.exists() or writer.is_symlink():
        raise ConfigError('Inspect local/backup-writer.json and verify writer recovery using docs/recovery.md before retrying.')
    env, remote = repository_environment(ROOT, allow_local_repository)
    # Verify credentials/repository before interrupting any service; init is explicit.
    restic(['snapshots', '--json'], env)
    model = compose_model()
    project = load_env()['COMPOSE_PROJECT_NAME']
    desired = set(model['services'])
    services = sorted(desired if services is None else set(services))
    if not services or set(services) - desired:
        raise ConfigError('Select one or more services in the managed Compose model for backup.')
    full = set(services) == desired
    validate_storage({'services': {name: model['services'][name] for name in services}})
    records = inventory(model, services, project, state_policy())
    if sorted(record['service'] for record in records) != services:
        raise ConfigError('Backup requires an exact inventory of the requested services.')
    writers = [record for record in records if record['was_running'] and
               any(not mount.get('exclude') for mount in record['mounts'])]
    if any(record['service'] == 'pihole' for record in writers) and not allow_dns_interruption:
        raise ConfigError('Pi-hole needs a brief consistent-backup stop. Arrange DNS continuity, then use --allow-dns-interruption.')
    stage = ROOT / 'local/backup-stage'
    if stage.exists() or stage.is_symlink():
        raise ConfigError('Backup staging already exists; inspect and remove stale private staging before retrying.')
    stage.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    stage.mkdir(mode=0o700)
    previous_umask = os.umask(0o077)
    try:
        (stage / 'archives').mkdir(mode=0o700)
        files = copy_private_config(stage, model, services)
        revisions = installed_revisions(stage, records, previous_source_commits)
        commit = source_commit()
        writer_services = {record['service'] for record in writers}
        for record in records:
            # Each application has independent state. Pause only its writer for
            # its own archives, so large optional data never extends DNS downtime.
            record['capture_started_at'] = now()
            with paused_writer(record, project) if record['service'] in writer_services else nullcontext():
                for index, mount in enumerate(record['mounts']):
                    if mount.get('exclude'):
                        continue
                    name = record['service'] + '-' + str(index) + '.tar'
                    path = stage / 'archives' / name
                    copy_archive(record['container_id'], mount['target'], path)
                    mount.update(archive='archives/' + name, restore_path='state/' + record['service'] + '/' + str(index))
                record['captured_at'] = now()
            # Validate and hash the immutable staged files outside the service pause.
            for mount in record['mounts']:
                if not mount.get('exclude'):
                    path = stage / mount['archive']
                    archive_members(path)
                    mount['sha256'] = digest(path)
        manifest = {'schema_version': 1, 'created_at': now(), 'project': project,
                    'source_commit': commit, 'installed_source_commits': revisions,
                    'services': records, 'configuration': files,
                    'ownership': 'Numeric UID/GID and modes remain authoritative in each tar archive.'}
        atomic_write(stage / 'manifest.json', json.dumps(manifest, indent=2) + '\n')
        # Relative inputs give stable snapshot paths independent of checkout location.
        tags = ['--tag', 'home-pi', '--tag', 'home-pi-full' if full else 'home-pi-scoped']
        if not full:
            tags.extend(['--tag', 'services-' + '+'.join(services)])
        if previous_source_commits is not None:
            tags.extend(['--tag', 'home-pi-rollback'])
        response = restic(['backup', '--json', *tags, '--group-by', 'host,paths,tags', '--host', project,
                           'manifest.json', 'archives', 'config'], env, cwd=stage)
        summaries = []
        for line in response.stdout.splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if item.get('message_type') == 'summary':
                summaries.append(item)
        snapshot = summaries[-1].get('snapshot_id', '') if summaries else ''
        if not SNAPSHOT_RE.fullmatch(snapshot):
            raise ConfigError('Restic did not return an exact successful snapshot ID; no backup success was recorded.')
        verified = json.loads(restic(['snapshots', '--json', snapshot], env).stdout)
        if len(verified) != 1 or verified[0].get('id') != snapshot:
            raise ConfigError('The completed snapshot could not be verified in the repository.')
        result = {'schema_version': 1, 'observed_at': now(), 'snapshot_id': snapshot,
                  'services': services, 'source_commit': commit,
                  'off_device_required': remote, 'local_test_only': not remote}
    except ConfigError:
        raise
    except Exception:
        raise ConfigError('Backup failed. Check private storage and writer readiness before retrying.') from None
    finally:
        try:
            shutil.rmtree(stage)
        finally:
            os.umask(previous_umask)
    result['completed_at'] = now()
    result['observed_at'] = result['completed_at']
    marker = json.dumps(result, indent=2) + '\n'
    atomic_write(ROOT / 'local/last-backup.json', marker)
    if remote and full:
        atomic_write(ROOT / FULL_BACKUP_MARKER, marker)
    return result


def list_snapshots(allow_local_repository=False):
    env, remote = repository_environment(ROOT, allow_local_repository)
    rows = json.loads(restic(['snapshots', '--json'], env).stdout or '[]')
    snapshots = [{'id': row.get('id', ''), 'time': row.get('time', ''),
                  'hostname': row.get('hostname', ''), 'tags': row.get('tags') or []}
                 for row in rows if isinstance(row, dict)]
    return {'schema_version': 1, 'local_test_only': not remote, 'snapshots': snapshots}


def forget_snapshots(apply=False, allow_local_repository=False, keep_daily=7, keep_weekly=4, keep_monthly=6):
    if any(value < 1 for value in (keep_daily, keep_weekly, keep_monthly)):
        raise ConfigError('Retention counts must be positive integers.')
    project = load_env().get('COMPOSE_PROJECT_NAME', '')
    if not PROJECT_RE.fullmatch(project):
        raise ConfigError('COMPOSE_PROJECT_NAME is missing or invalid.')
    env, remote = repository_environment(ROOT, allow_local_repository)
    args = ['forget', '--host', project,
            '--tag', 'home-pi,home-pi-full', '--tag', 'home-pi,home-pi-scoped',
            '--group-by', 'host,paths,tags', '--keep-tag', 'home-pi-rollback',
            '--keep-daily', str(keep_daily), '--keep-weekly', str(keep_weekly),
            '--keep-monthly', str(keep_monthly), '--json']
    groups = json.loads(restic([*args, '--dry-run'], env).stdout or '[]')
    keep_ids = [item.get('id', '') for group in groups if isinstance(group, dict) for item in (group.get('keep') or [])]
    remove_ids = [item.get('id', '') for group in groups if isinstance(group, dict) for item in (group.get('remove') or [])]
    if apply:
        marker = ROOT / FULL_BACKUP_MARKER
        if marker.is_file() and not marker.is_symlink():
            try:
                protected = json.loads(marker.read_text()).get('snapshot_id')
            except (OSError, ValueError, AttributeError):
                protected = None
            if protected and protected in remove_ids:
                raise ConfigError('Refusing to forget the current recorded full backup snapshot.')
        if remove_ids:
            restic(args, env)
    return {'schema_version': 1, 'dry_run': not apply, 'project': project,
            'keep_count': len(keep_ids), 'remove_count': len(remove_ids),
            'remove_ids': remove_ids, 'local_test_only': not remote}


def main(argv=None):
    raw_args = list(sys.argv[1:] if argv is None else argv)
    try:
        if raw_args and raw_args[0] == 'snapshots':
            sub = argparse.ArgumentParser(prog='pi backup snapshots', description='List snapshots using local/backup.env.')
            sub.add_argument('--allow-local-repository', action='store_true')
            sub.add_argument('--json', action='store_true')
            opts = sub.parse_args(raw_args[1:])
            result = list_snapshots(opts.allow_local_repository)
            if opts.json:
                print(json.dumps(result, indent=2))
            elif not result['snapshots']:
                print('No snapshots recorded in this repository.')
            else:
                for item in result['snapshots']:
                    tags = ','.join(item['tags'])
                    print(f"{item['id']}  {item['time']}  {item['hostname']}  [{tags}]")
            return 0
        if raw_args and raw_args[0] == 'forget':
            sub = argparse.ArgumentParser(prog='pi backup forget', description='Preview or apply tag-grouped snapshot retention.')
            sub.add_argument('--apply', action='store_true', help='Remove snapshots selected by the policy (defaults to dry-run preview).')
            sub.add_argument('--allow-local-repository', action='store_true')
            sub.add_argument('--keep-daily', type=int, default=7)
            sub.add_argument('--keep-weekly', type=int, default=4)
            sub.add_argument('--keep-monthly', type=int, default=6)
            sub.add_argument('--json', action='store_true')
            opts = sub.parse_args(raw_args[1:])
            if opts.apply:
                reject_root()
            with command_lock() if opts.apply else nullcontext():
                result = forget_snapshots(opts.apply, opts.allow_local_repository,
                                          opts.keep_daily, opts.keep_weekly, opts.keep_monthly)
            if opts.json:
                print(json.dumps(result, indent=2))
            else:
                mode = 'Applied retention' if opts.apply else 'Retention preview (dry run)'
                print(f"{mode}: keep {result['keep_count']}, remove {result['remove_count']}.")
            return 0
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('--services', nargs='+')
        parser.add_argument('--allow-dns-interruption', action='store_true')
        parser.add_argument('--allow-local-repository', action='store_true')
        parser.add_argument('--json', action='store_true')
        args = parser.parse_args(raw_args)
        reject_root()
        with command_lock():
            result = create_backup(args.services, args.allow_dns_interruption, args.allow_local_repository)
        if args.json:
            print(json.dumps(result))
        else:
            print('Encrypted backup verified: ' + result['snapshot_id'])
            if result['local_test_only']:
                print('LOCAL TEST ONLY: this does not satisfy off-device recovery.')
        return 0
    except (ConfigError, OSError, ValueError) as exc:
        print(str(exc) if isinstance(exc, ConfigError) else 'Backup failed; check private configuration and storage permissions.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
