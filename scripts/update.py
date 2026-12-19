#!/usr/bin/env python3
"""Apply an explicitly reviewed checkout to one scope with a verified backup."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import uuid

sys.dont_write_bytecode = True
from lib.config import ConfigError, ROOT, atomic_write, command_lock, docker, load_env, reject_root, run_compose
from lib.deployment import NEW_MEDIA_SERVICES, pending_updates
from lib import chat_model
import releases
from backup import create_backup, inventory, state_policy

REVISION = re.compile(r'^[0-9a-f]{40}$')
IMAGE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:/-]*@sha256:[0-9a-f]{64}$')
SERVICE = re.compile(r'^[a-z][a-z0-9-]*$')
CORE = {'pihole', 'tailscale', 'homer'}
MEDIA = {'media-vpn'} | releases.MOUNTS.keys()
WATCHTOWER_FIELDS = ('{"id":{{json .Id}},"project":{{json (index .Config.Labels "com.docker.compose.project")}},'
                    '"service":{{json (index .Config.Labels "com.docker.compose.service")}},'
                    '"running":{{json .State.Running}},"restart":{{json .HostConfig.RestartPolicy.Name}},'
                    '"image_id":{{json .Image}}}')


def now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def git(*args):
    result = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ConfigError('Git revision verification failed; use a reviewed full commit already present in this checkout.')
    return result.stdout.strip()


def verify_revision(revision, previous=None):
    if not REVISION.fullmatch(revision or '') or (previous and not REVISION.fullmatch(previous)):
        raise ConfigError('Supply full lowercase 40-character commit IDs; mutable branches/tags are not update approval.')
    if git('rev-parse', '--verify', revision + '^{commit}') != revision or git('rev-parse', 'HEAD') != revision:
        raise ConfigError('The requested revision must exactly match the checked-out HEAD. Review and check out the candidate yourself before updating.')
    if git('status', '--porcelain', '--untracked-files=all'):
        raise ConfigError('The checkout has uncommitted code changes. Commit and review the exact candidate before updating; private ignored state is allowed.')
    if previous and git('rev-parse', '--verify', previous + '^{commit}') != previous:
        raise ConfigError('The previous deployment revision must be an existing full commit.')


def clean_commit():
    """Return the exact 40-character HEAD commit only when the checkout tree is clean."""
    try:
        head = git('rev-parse', '--verify', 'HEAD^{commit}')
        if not REVISION.fullmatch(head):
            return None
        if subprocess.run(['git', 'status', '--porcelain', '--untracked-files=all'],
                          cwd=ROOT, capture_output=True, text=True, timeout=30).stdout.strip():
            return None
        return head
    except (ConfigError, OSError, subprocess.SubprocessError):
        return None


def deployment_record(commit, row):
    return {'source_commit': commit, 'image_id': row['image_id'], 'repo_digests': row['repo_digests'],
            **({'releases': row['releases']} if row.get('releases') else {})}


def record_clean_deployment(model, services, project):
    """Record initial deployment provenance when started from a clean reviewed commit."""
    services = sorted(set(services or ()))
    if not services or not isinstance(model, dict) or not model.get('services'):
        return
    if any(not IMAGE.fullmatch(str(model['services'].get(name, {}).get('image', ''))) for name in services):
        return
    commit = clean_commit()
    if not commit:
        return
    try:
        deployment = deployment_state(project)
        require_resolved(deployment, services)
        records = inventory(model, services, project, state_policy())
        releases.require_matching(ROOT, model['services'], records)
    except (ConfigError, OSError, ValueError, KeyError, TypeError):
        return
    changed = False
    for row in records:
        name = row['service']
        if not row['was_running'] or row['image_reference'] != model['services'][name]['image']:
            continue
        if name not in deployment['services']:
            deployment['services'][name] = deployment_record(commit, row)
            changed = True
    if changed:
        save_deployment(deployment)


def static_validation():
    result = subprocess.run([str(ROOT / 'scripts/validate.sh')], cwd=ROOT, capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise ConfigError('Static candidate validation failed; fix its dummy configuration/lint checks before updating.')


def selected_model():
    from modules import selected, validate
    from service_config import check_docker_versions, validate_services, check_ownership
    from access import validate_access
    check_docker_versions()
    model = validate(selected())
    env = load_env()
    validate_services(env, model['services'])
    check_ownership(env, model['services'])
    validate_access(model, env)
    return model


def configuration_fingerprint(model):
    """Keep secret/configuration hashes in memory; never include them in reports."""
    paths = {ROOT / '.env', ROOT / 'local/selection.json'}
    active_secrets = set()
    for spec in model.get('services', {}).values():
        for secret in spec.get('secrets', []):
            name = secret if isinstance(secret, str) else secret.get('source')
            if not isinstance(name, str):
                raise ConfigError('Invalid active Compose secret reference.')
            active_secrets.add(name)
    for name in active_secrets:
        secret = model.get('secrets', {}).get(name, {})
        if not isinstance(secret, dict) or not isinstance(secret.get('file'), str):
            raise ConfigError('Updates require file-backed active Compose secrets with a stable private source.')
        path = Path(secret['file'])
        paths.add(path if path.is_absolute() else ROOT / path)
    result = {}
    for path in sorted(paths):
        try:
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode):
                raise ConfigError('Update configuration and secret sources must be regular files, not symlinks.')
            checksum = hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    checksum.update(block)
            after = path.lstat()
            if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
                raise ConfigError('Private configuration changed while it was being checked; retry after completing edits.')
            result[str(path)] = checksum.digest()
        except OSError:
            raise ConfigError('An update configuration or active secret source is unavailable; no secret values were printed.') from None
    return result


def _require_separate_core(chosen):
    if chosen & CORE and chosen - CORE:
        raise ConfigError('Update core DNS/remote-access/portal and optional applications in separate operations.')


def update_scope(model, services=None, module=None):
    if bool(services) == bool(module):
        raise ConfigError('Choose explicit --services IDs or one --module ID.')
    if module:
        from modules import selected, resolve, metadata_for_services
        if module not in selected():
            raise ConfigError('The update module must already be selected.')
        services = list(metadata_for_services(resolve([module])))
    if not isinstance(services, list) or not services or any(not isinstance(name, str) or not SERVICE.fullmatch(name) for name in services):
        raise ConfigError('An explicit nonempty list of valid services is required.')
    chosen = set(services)
    if chosen - set(model['services']):
        raise ConfigError('An update service is absent from the selected model; enable/reconcile its module first.')
    # The two Unix socket protocols must roll together with the shared VPN namespace.
    media = MEDIA & model['services'].keys()
    if chosen & media:
        chosen.update(media)
    # Namespace owners and consumers must be recreated together. This handles
    # Gluetun/Webtop without hard-coding a browser-specific update branch.
    changed = True
    while changed:
        changed = False
        for name, spec in model['services'].items():
            mode = spec.get('network_mode', '')
            if not mode.startswith('service:'):
                continue
            owner = mode.split(':', 1)[1]
            if owner not in model['services']:
                raise ConfigError('A service network namespace owner is missing from the selected model.')
            if chosen & {name, owner} and not {name, owner} <= chosen:
                chosen.update((name, owner))
                changed = True
    _require_separate_core(chosen)
    for name in chosen:
        image = model['services'][name].get('image', '')
        if not isinstance(image, str) or not IMAGE.fullmatch(image) or model['services'][name].get('build'):
            raise ConfigError('Every updated service requires a reviewed immutable sha256 image reference; local builds and mutable tags are refused.')
    return sorted(chosen)


def watchtower_inventory(project):
    identifiers = docker('ps', '--all', '--filter', 'label=com.docker.compose.project=' + project,
                         '--filter', 'label=com.docker.compose.service=watchtower', '--format', '{{.ID}}').stdout.split()
    if len(identifiers) > 1:
        raise ConfigError('Multiple project Watchtower containers found; resolve the exact inventory before retirement.')
    if not identifiers:
        return None
    try:
        record = json.loads(docker('inspect', '--format', WATCHTOWER_FIELDS, identifiers[0]).stdout)
    except ValueError:
        raise ConfigError('Invalid Watchtower ownership inventory.') from None
    if not isinstance(record, dict) or record.get('project') != project or record.get('service') != 'watchtower' or not isinstance(record.get('id'), str) or not re.fullmatch(r'[a-f0-9]{12,64}', record['id']) or type(record.get('running')) is not bool:
        raise ConfigError('Watchtower ownership could not be verified; no container was stopped.')
    return record


def retire_watchtower(project):
    record = watchtower_inventory(project)
    result = {'schema_version': 1, 'observed_at': now(), 'project': project,
              'operation': 'retire-watchtower', 'status': 'NEEDS_CONFIGURATION', 'container': record}
    atomic_write(ROOT / 'local/watchtower-retirement.json', json.dumps(result, indent=2) + '\n')
    if record:
        # Stop alone is insufficient: an always restart policy may return after
        # daemon/host restart. Change only the exact verified container.
        docker('update', '--restart=no', record['id'])
        if record['running']:
            docker('stop', '--time', '30', record['id'], timeout=90)
        verified = watchtower_inventory(project)
        if not verified or verified['id'] != record['id'] or verified['running'] or verified.get('restart') not in ('no', ''):
            result['status'] = 'FAIL'
            atomic_write(ROOT / 'local/watchtower-retirement.json', json.dumps(result, indent=2) + '\n')
            raise ConfigError('Watchtower retirement was not verified. Check the exact project container before continuing.')
    result['status'] = 'PASS'
    atomic_write(ROOT / 'local/watchtower-retirement.json', json.dumps(result, indent=2) + '\n')
    return result


def deployment_state(project=None, *, root=None):
    local = (root or ROOT) / 'local'
    path = local / 'current-deployment.json'
    data = {'schema_version': 1, 'services': {}}
    if path.exists() or path.is_symlink():
        from lib.recovery import private_file
        private_file(path, 'Deployment state')
        try:
            data = json.loads(path.read_bytes())
            if type(data['schema_version']) is not int or data['schema_version'] != 1:
                raise ValueError()
            for name, row in data['services'].items():
                if (not SERVICE.fullmatch(name) or not REVISION.fullmatch(row['source_commit'])
                        or not isinstance(row['image_id'], str)):
                    raise ValueError()
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ConfigError('Invalid private deployment marker. Verify inventory before updating.') from None
    data['pending'] = pending_updates(local, data, project)
    return data


def save_deployment(state):
    # Pending groups and installed commits move together, including after power loss.
    local = ROOT / 'local'
    atomic_write(local / 'current-deployment.json', json.dumps(state, indent=2) + '\n')
    directory = os.open(local, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def require_resolved(state, services):
    affected = set(services)
    if affected & MEDIA:
        affected.update(MEDIA)
    if any(affected.intersection(row['services']) for row in state['pending']):
        raise ConfigError('An update is unresolved. Run ./pi update --reconcile at its candidate revision or recover the matching snapshot in isolation.')


def prior_revisions(records, previous_revision=None, *, project=None, model=None):
    state = deployment_state(project)
    names = [row['service'] for row in records]
    # A new candidate can add a namespace consumer to an older pending group.
    require_resolved(state, update_scope(model, services=names) if model and state['pending'] else names)
    previous = {}
    for record in records:
        service = record['service']
        old = state['services'].get(service)
        if old:
            if old['image_id'] != record['image_id'] or old.get('releases') != record.get('releases'):
                raise ConfigError('Installed image or release differs from its deployment marker. Reconcile unreviewed changes before updating.')
            if previous_revision and previous_revision != old['source_commit']:
                raise ConfigError('Explicit previous revision disagrees with recorded installed state.')
            previous[service] = old['source_commit']
        elif previous_revision:
            previous[service] = previous_revision
        else:
            raise ConfigError('Initial migration needs --previous-revision FULL40 from the retained installed-code inventory. Do not infer it from candidate HEAD.')
    return state, previous


def record_update(record, history):
    record['observed_at'] = now()
    text = json.dumps(record, indent=2) + '\n'
    atomic_write(history, text)
    atomic_write(ROOT / 'local/last-update.json', text)


def doctor(services, seconds):
    result = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/doctor.py'), '--json', '--wait', str(min(seconds, 300)), '--services', *services],
                            cwd=ROOT, capture_output=True, text=True, timeout=min(seconds, 300) + 120)
    if result.returncode:
        raise ConfigError('Updated services did not pass scoped doctor checks; consult the recorded recovery steps.')


def apply_update(revision, services=None, module=None, previous_revision=None, allow_dns_interruption=False, wait_seconds=300, retire=False, migrate_stopped_media=False):
    verify_revision(revision, previous_revision)
    static_validation()
    model = selected_model()
    fingerprint = configuration_fingerprint(model)
    services = update_scope(model, services, module)
    env = load_env()
    project = env['COMPOSE_PROJECT_NAME']
    updater = watchtower_inventory(project)
    if updater and updater['running'] and not retire:
        raise ConfigError('Project Watchtower is still active. Explicitly retire it with --retire-watchtower before the reviewed update.')
    previous_services = services
    if migrate_stopped_media:
        if module != 'media':
            raise ConfigError('Use --migrate-stopped-media only with --module media.')
        previous_services = sorted(set(services) - NEW_MEDIA_SERVICES)
        for name in sorted(NEW_MEDIA_SERVICES):
            if docker('ps', '--all', '--filter', 'label=com.docker.compose.project=' + project,
                      '--filter', 'label=com.docker.compose.service=' + name, '--quiet').stdout.strip():
                raise ConfigError('An Anime bridge or gateway already exists. Inspect this partial deployment before migration.')
    records = inventory(model, previous_services, project, state_policy(), legacy_media=migrate_stopped_media)
    if not migrate_stopped_media and any(not record['was_running'] for record in records):
        raise ConfigError('Update scope contains stopped services. They were preserved; deliberately start/re-enable them before an update, or choose only running services.')
    deployment, previous = prior_revisions(records, previous_revision, project=project, model=model)
    if 'pihole' in services and not allow_dns_interruption:
        raise ConfigError('Arrange household DNS continuity before using --allow-dns-interruption for a Pi-hole update.')
    if deployment['pending']:
        # Import an older build's unresolved operation before overwriting last-update.
        save_deployment(deployment)
    identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:8]
    history = ROOT / 'local/update-history' / (identifier + '.json')
    record = {'schema_version': 1, 'operation': 'update', 'status': 'NEEDS_CONFIGURATION', 'started_at': now(),
              'source_commit': revision, 'previous_source_commits': previous, 'project': project,
              'services': services, 'snapshot_id': None, 'phase': 'validated',
              'previous_images': {row['service']: {
                  'image_id': row['image_id'], 'reference': row['image_reference'], 'repo_digests': row['repo_digests'],
                  'container_id': row.get('container_id'), 'releases': row.get('releases')} for row in records},
              'next_action': 'No candidate images applied yet.'}
    record_update(record, history)
    try:
        if retire:
            retire_watchtower(project)
        if configuration_fingerprint(model) != fingerprint:
            raise ConfigError('Private configuration changed before backup; retry after reviewing the intended configuration.')
        record['phase'] = 'backup'
        record_update(record, history)
        backup = create_backup(services=previous_services, allow_dns_interruption=allow_dns_interruption,
                               allow_local_repository=False, previous_source_commits=previous,
                               legacy_media=migrate_stopped_media)
        snapshot = backup.get('snapshot_id', '')
        if not re.fullmatch(r'[0-9a-f]{64}', snapshot) or backup.get('local_test_only') or not backup.get('off_device_required') or sorted(backup.get('services', [])) != previous_services:
            raise ConfigError('An exact verified off-device backup of the update scope is required before pulling images.')
        record['snapshot_id'] = snapshot
        record['phase'] = 'pull'
        record_update(record, history)
        run_compose('pull', *services, timeout=1800)
        # The local candidate can be edited while a long backup/pull runs.
        verify_revision(revision, previous_revision)
        if configuration_fingerprint(model) != fingerprint:
            raise ConfigError('Private configuration or an active secret changed after backup; no candidate containers were recreated.')
        if selected_model() != model:
            raise ConfigError('The selected Compose model changed after backup; no candidate containers were recreated.')
        activating = {name: model['services'][name] for name in services}
        if 'private-chat' in activating:
            chat_model.verify(ROOT)
        if migrate_stopped_media:
            from service_config import prepare_bind_directories
            if inventory(model, previous_services, project, state_policy(), legacy_media=True) != records:
                raise ConfigError('Legacy containers changed during the migration. Inspect before retrying.')
            prepare_bind_directories({'services': activating}, env)
        releases.stage(ROOT, activating)
        record.update(phase='recreate', next_action='The candidate may have opened application data. Verify the entire group and follow docs/updates.md before retrying.')
        deployment['pending'].append(record)
        save_deployment(deployment)
        record_update(record, history)
        run_compose('up', '-d', '--no-deps', '--no-build', '--force-recreate', '--pull', 'never', '--wait', '--wait-timeout', str(wait_seconds), *services, timeout=wait_seconds + 120)
        record['phase'] = 'readiness'
        save_deployment(deployment)
        record_update(record, history)
        doctor(services, wait_seconds)
        finish_candidate(deployment, record, model)
        record.update(status='PASS', phase='complete', completed_at=now(),
                      next_action='Verify the affected live client flows; retain the matching snapshot, previous images, and revision for recovery.')
        record_update(record, history)
        return record
    except (ConfigError, OSError, ValueError, subprocess.SubprocessError):
        record.update(status='FAIL', failed_at=now(),
                      next_action='Inspect scoped doctor and retained inventory. Keep current data. If recovery is needed, stop only affected writers deliberately, restore the recorded matching snapshot into an isolated target, and follow docs/updates.md; do not downgrade images over migrated data.')
        record_update(record, history)
        raise ConfigError('Update failed; private local/last-update.json records the phase, prior images, and matching snapshot. Candidate state was retained for deliberate service-specific recovery.') from None


def candidate_inventory(record, model):
    services = record['services']
    if update_scope(model, services=services) != sorted(services):
        raise ConfigError('Pending update scope changed. Inspect the original selection before reconciling.')
    after = inventory(model, services, record['project'], state_policy())
    if sorted(row['service'] for row in after) != sorted(services):
        raise ConfigError('The full pending group must be present before reconciling.')
    releases.require_matching(ROOT, model['services'], after)
    for row in after:
        name = row['service']
        if not row['was_running'] or row['image_reference'] != model['services'][name]['image']:
            raise ConfigError('Running container does not match the candidate image. Inspect state before reconciling.')
        previous = record['previous_images'].get(name)
        if not previous:
            continue  # Extra services introduced by the explicit legacy migration.
        old_id = previous.get('container_id')
        if old_id and (not row.get('container_id') or old_id == row['container_id']):
            raise ConfigError('A pre-update container remains. Verify the entire group before reconciling.')
        if not old_id and record['phase'] == 'recreate' and previous['image_id'] == row['image_id']:
            raise ConfigError('Earlier update evidence cannot confirm recreation. Verify the migration in isolation.')
    return after


def finish_candidate(deployment, record, model):
    verify_revision(record['source_commit'])
    for row in candidate_inventory(record, model):
        deployment['services'][row['service']] = deployment_record(record['source_commit'], row)
    deployment['pending'].remove(record)
    save_deployment(deployment)


def reconcile_update(wait_seconds=300, services=None):
    """Verify a whole candidate group after an interrupted recreation or readiness check."""
    project = load_env()['COMPOSE_PROJECT_NAME']
    deployment = deployment_state(project)
    matches = [row for row in deployment['pending'] if not services or set(services) == set(row['services'])]
    if not matches:
        raise ConfigError('No matching pending update. Check the full service group in the private deployment record.')
    if len(matches) != 1:
        raise ConfigError('Multiple updates need review. Pass --reconcile --services with one complete pending group.')
    pending = matches[0]
    verify_revision(pending['source_commit'])
    model = selected_model()
    candidate_inventory(pending, model)
    doctor(pending['services'], wait_seconds)
    finish_candidate(deployment, pending, model)
    identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:8]
    history = ROOT / 'local/update-history' / (identifier + '.json')
    record = {**pending, 'status': 'PASS', 'phase': 'complete', 'completed_at': now(),
              'next_action': 'Reconciled readiness for the recreated candidate; retain the matching snapshot for recovery.'}
    record.pop('failed_at', None)
    record_update(record, history)
    return record


def recreate_services(services=None, module=None, allow_dns_interruption=False, wait_seconds=300):
    """Apply private configuration changes when pinned images are unchanged."""
    model = selected_model()
    services = update_scope(model, services, module)
    env = load_env()
    project = env['COMPOSE_PROJECT_NAME']
    require_resolved(deployment_state(project), services)
    records = inventory(model, services, project, state_policy())
    if any(not row['was_running'] for row in records):
        raise ConfigError('Recreate scope contains stopped services. Start or enable them explicitly first.')
    for row in records:
        if row['image_reference'] != model['services'][row['service']]['image']:
            raise ConfigError('Running image differs from the Compose pin; use ./pi update for backed-up image changes.')
    releases.require_matching(ROOT, model['services'], records)
    if 'pihole' in services and not allow_dns_interruption:
        raise ConfigError('Arrange household DNS continuity before using --allow-dns-interruption to recreate Pi-hole.')
    if 'private-chat' in services:
        chat_model.verify(ROOT)
    run_compose('up', '-d', '--no-deps', '--no-build', '--force-recreate', '--pull', 'never',
                '--wait', '--wait-timeout', str(wait_seconds), *services, timeout=wait_seconds + 120)
    doctor(services, wait_seconds)
    return {'schema_version': 1, 'operation': 'recreate', 'status': 'PASS', 'observed_at': now(),
            'project': project, 'services': services,
            'next_action': 'Configuration applied without changing image pins; verify live client behavior.'}


def _requested_scope(args):
    """Resolve the recreate shortcut from metadata only, including for a dry run."""
    if len(args.services) + len(args.module) > 1 or (args.targets and (args.services or args.module)):
        raise ConfigError('Specify the scope once. Use one module or a list of services.')
    services = args.services[0] if args.services else None
    module = args.module[0] if args.module else None
    if not args.recreate_only:
        return services, module

    from modules import catalog
    entries = catalog()
    if args.targets:
        if len(args.targets) == 1 and args.targets[0] in entries and args.targets[0] not in CORE:
            module = args.targets[0]
        else:
            services = args.targets
    if module is not None and module not in entries:
        raise ConfigError('Unknown module. Check ./pi modules --catalog for available IDs.')
    if services:
        known = CORE | {service for entry in entries.values() for service in entry['services']}
        chosen = set(services)
        if chosen - known or len(chosen) != len(services):
            raise ConfigError('Recreate one module or list distinct service names. Check ./pi modules --catalog for module IDs.')
        _require_separate_core(chosen)
    if not module and not services:
        raise ConfigError('Supply a module ID or one or more service names to recreate.')
    return services, module


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    recreate = '--recreate-only' in argv
    parser = argparse.ArgumentParser(prog='pi recreate' if recreate else 'pi update', allow_abbrev=False,
                                     description=recreate_services.__doc__ if recreate else __doc__)
    if recreate:
        parser.add_argument('targets', nargs='*', metavar='NAME', help='One module ID or one or more service names.')
        parser.set_defaults(revision=None, previous_revision=None, retire_watchtower=False,
                            migrate_stopped_media=False, reconcile=False)
    else:
        parser.set_defaults(targets=[])
        parser.add_argument('--revision', '--candidate', dest='revision')
        parser.add_argument('--previous-revision')
        parser.add_argument('--retire-watchtower', action='store_true')
        parser.add_argument('--migrate-stopped-media', action='store_true',
                            help='Back up stopped, checkout-mounted Media services and move to pinned runtime files.')
        parser.add_argument('--reconcile', action='store_true', help='Verify one pending update. Use --services with the complete group if more than one is pending.')
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument('--services', nargs='+', action='append', default=[])
    scope.add_argument('--module', action='append', default=[])
    parser.add_argument('--recreate-only', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--allow-dns-interruption', action='store_true')
    parser.add_argument('--wait-seconds', type=int, default=300)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_intermixed_args(argv) if recreate else parser.parse_args(argv)
    try:
        reject_root()
        args.services, args.module = _requested_scope(args)
        if args.migrate_stopped_media and (not args.revision or args.module != 'media'):
            raise ConfigError('Use --migrate-stopped-media only with --revision FULL40 --module media.')
        if not 1 <= args.wait_seconds <= 21600:
            raise ConfigError('--wait-seconds must be between 1 and 21600; choose a documented migration window.')
        standalone_retire = args.retire_watchtower and not args.revision and not args.services and not args.module and not args.reconcile
        standalone_reconcile = args.reconcile and not args.revision and not args.previous_revision and not args.module and not args.retire_watchtower
        if not (standalone_retire or standalone_reconcile or args.recreate_only) and (
                args.reconcile or not args.revision or not (args.services or args.module)):
            raise ConfigError('Use --revision FULL40 with --services or --module, --reconcile [--services ...], or standalone --retire-watchtower.')
        if args.dry_run:
            if args.recreate_only or standalone_reconcile:
                print(json.dumps({'status': 'NEEDS_CONFIGURATION', 'dry_run': True,
                                  'operation': 'recreate' if args.recreate_only else 'reconcile',
                                  'requested_services': args.services, 'requested_module': args.module,
                                  'next_action': ('No deployment checked or changed. Live recreation includes coupled services.'
                                                  if args.recreate_only else 'Dry run invoked no external commands or writes.')}))
                return 0
            print(json.dumps({'status': 'NEEDS_CONFIGURATION', 'dry_run': True, 'requested_services': args.services, 'requested_module': args.module,
                              'steps': ['verify stopped legacy Media containers' if args.migrate_stopped_media else 'verify reviewed checkout and scoped running inventory', 'retire exact project updater only if requested', 'verify off-device backup', 'pull pinned selected images', 'recreate namespace-related selected services only', 'run scoped doctor and retain recovery record'],
                              'next_action': 'Dry run invoked no external commands or writes; use the actual review/migration procedure before applying.'}))
            return 0
        with command_lock():
            if standalone_retire:
                result = retire_watchtower(load_env()['COMPOSE_PROJECT_NAME'])
            elif standalone_reconcile:
                result = reconcile_update(args.wait_seconds, args.services)
            elif args.recreate_only:
                result = recreate_services(args.services, args.module, args.allow_dns_interruption, args.wait_seconds)
            else:
                result = apply_update(args.revision, args.services, args.module, args.previous_revision, args.allow_dns_interruption, args.wait_seconds, args.retire_watchtower, args.migrate_stopped_media)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print('PASS: requested maintenance completed; retain the private operation record and verify live client behavior.')
        return 0
    except (ConfigError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(str(exc) if isinstance(exc, ConfigError) else 'Update operation failed; private diagnostics were suppressed.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
