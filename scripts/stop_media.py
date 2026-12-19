"""Stop only this checkout's Media processes, even if Compose validation fails."""
import argparse
import json
import re

from lib.config import PROJECT_RE, ROOT, ConfigError, command_lock, docker, load_env, reject_root

ANIME = ('anime-gateway', 'anime', 'anime-bridge')
MEDIA = ('media-gateway', 'torrserver', 'media-vpn')
LABEL = 'com.docker.compose.'
INSPECT = '[{{json .Id}},' + ','.join(
    '{{json (index .Config.Labels "' + LABEL + key + '")}}'
    for key in ('project', 'project.working_dir', 'service', 'oneoff')) + ']'


def _targets(project, services):
    # Collect and verify every ID before stopping anything. Never stop by name,
    # expand dependencies or stop an unrelated container sharing the project.
    targets = []
    for service in services:
        ids = docker('ps', '--no-trunc', '--quiet', '--filter', f'label={LABEL}project={project}',
                     '--filter', f'label={LABEL}service={service}').stdout.split()
        if not ids:
            continue
        if len(ids) != 1 or not re.fullmatch('[a-f0-9]{64}', ids[0]):
            raise ConfigError('Ambiguous media containers. Verify the local Compose project before stopping.')
        try:
            identity = json.loads(docker('inspect', '--format', INSPECT, ids[0]).stdout)
        except ValueError:
            identity = None
        if identity != [ids[0], project, str(ROOT), service, 'False']:
            raise ConfigError('Media container identity differs from this checkout. No stop attempted.')
        targets.append((service, ids[0]))
    return targets


def main(argv):
    parser = argparse.ArgumentParser(prog='pi stop-media', description=__doc__)
    parser.add_argument('--anime-only', action='store_true', help='Leave the queue and playback running.')
    parser.add_argument('--dry-run', action='store_true')
    options = parser.parse_args(argv)
    reject_root()
    services = ANIME if options.anime_only else ANIME + MEDIA
    if options.dry_run:
        print('Would verify and stop running instances of ' + ', '.join(services) + '.')
        return 0
    with command_lock():
        project = load_env().get('COMPOSE_PROJECT_NAME', '')
        if not PROJECT_RE.fullmatch(project):
            raise ConfigError('Restore the exact installed COMPOSE_PROJECT_NAME before stopping.')
        targets = _targets(project, services)
        for service, identifier in targets:
            docker('stop', '--time', '30', identifier, timeout=75)
            print('Stopped ' + service + '.')
        if _targets(project, services):
            raise ConfigError('Some media containers are still running. Inspect the local project.')
        if not targets:
            print('No running matches. Verify this checkout and project name.')
    print('Selection, data and private routes are unchanged. Repair configuration before restarting.')
    return 0
