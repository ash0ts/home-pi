#!/usr/bin/env python3
"""Validate immutable reviewed image references and optionally recheck ARM64 manifests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

from lib import config

ROOT = Path(__file__).resolve().parents[1]
SHA256 = re.compile(r'sha256:[a-f0-9]{64}')
REF = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._/-]*:[a-zA-Z0-9_.-]+@sha256:[a-f0-9]{64}$')
SERVICE_HEADER = re.compile(r'^  ([a-z0-9][a-z0-9_-]*):\s*(?:#.*)?$')
IMAGE_LINE = re.compile(r'^    image:\s*([^\s#]+)')


def service_references():
    paths = [ROOT / 'docker-compose.yaml', *sorted((ROOT / 'modules').glob('*/compose.yaml'))]
    rows = []
    for path in paths:
        if path.parent.name.startswith('_'):
            continue
        in_services = False
        current_service = None
        for raw in path.read_text().splitlines():
            stripped = raw.strip()
            if not stripped or stripped.startswith('#'):
                continue
            if not raw.startswith(' '):
                in_services = raw.rstrip() == 'services:'
                current_service = None
                continue
            if not in_services:
                continue
            header = SERVICE_HEADER.match(raw)
            if header:
                current_service = header.group(1)
                continue
            image_match = IMAGE_LINE.match(raw)
            if image_match and current_service:
                value = image_match.group(1).strip('"\'')
                if not REF.fullmatch(value) or ':latest@' in value:
                    raise ValueError('Every runnable image needs a reviewed readable release tag and real sha256 digest.')
                rows.append((current_service, value))
    if not rows:
        raise ValueError('No runnable image references found.')
    return rows


def inspect_manifest(reference):
    result = config.docker('buildx', 'imagetools', 'inspect', '--raw', reference, timeout=120)
    manifest = json.loads(result.stdout)
    platforms = []
    arm64_digest = None
    for row in manifest.get('manifests', []):
        plat = row.get('platform', {})
        os_name, arch, variant = plat.get('os', ''), plat.get('architecture', ''), plat.get('variant', '')
        if not os_name or not arch or os_name == 'unknown' or arch == 'unknown':
            continue
        label = f'{os_name}/{arch}' + (f'/{variant}' if variant else '')
        platforms.append(label)
        if os_name == 'linux' and arch == 'arm64' and not arm64_digest:
            arm64_digest = row.get('digest')
    if not arm64_digest or not SHA256.fullmatch(arm64_digest):
        raise ValueError('A referenced manifest lacks an ARM64 platform; use a verified multi-platform digest.')
    return reference, arm64_digest, platforms


def inspect_images(refs):
    with ThreadPoolExecutor(max_workers=4) as pool:
        return {ref: (arm64, plats) for ref, arm64, plats in pool.map(inspect_manifest, sorted(set(refs)))}


def check_lock(pairs, lock, registry):
    """A shared image still needs evidence for each service using it."""
    records = lock['images']
    if lock['schema_version'] != 1 or sorted((r['service'], r['reference']) for r in records) != sorted(pairs):
        raise ValueError('Service image selection does not match the lock.')
    images = {}
    for row in records:
        ref = row['reference']
        if ref != f"{row['repository']}:{row['tag']}@{row['digest']}":
            raise ValueError('Inconsistent image reference.')
        arm64, platforms = row['arm64_digest'], row['platforms']
        if not SHA256.fullmatch(arm64) or not any(p.split('/')[:2] == ['linux', 'arm64'] for p in platforms):
            raise ValueError('Missing ARM64 evidence in image lock.')
        if images.setdefault(ref, (arm64, platforms)) != (arm64, platforms):
            raise ValueError('Inconsistent evidence for a shared image.')
    if registry and inspect_images(images) != images:
        raise ValueError('Registry manifest does not match reviewed ARM64 evidence.')
    return len(images)


def write_lock(pairs, lock_path):
    existing = {}
    if lock_path.is_file():
        for row in json.loads(lock_path.read_text()).get('images', []):
            existing[row.get('service')] = row
            existing[row.get('repository')] = row
    inspected = inspect_images(ref for _, ref in pairs)
    images = []
    for service, ref in pairs:
        repo_tag, digest = ref.split('@', 1)
        repository, tag = repo_tag.rsplit(':', 1)
        arm64_digest, platforms = inspected[ref]
        prior = existing.get(service) or existing.get(repository) or {}
        entry = {
            'service': service,
            'repository': repository,
            'tag': tag,
            'digest': digest,
            'reference': ref,
            'arm64_digest': arm64_digest,
            'platforms': platforms,
            'documentation': prior.get('documentation', []),
        }
        images.append(entry)
    payload = {
        'schema_version': 1,
        'verified_at': datetime.now(timezone.utc).isoformat(),
        'method': 'Registry manifest inspection; ARM64 child manifests confirmed. Runtime evidence is separate.',
        'images': images,
    }
    config.atomic_write(lock_path, json.dumps(payload, indent=2) + '\n', mode=0o644)
    return len(images)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry', action='store_true', help='Read-only registry verification; no images pulled or containers run.')
    parser.add_argument('--write', action='store_true', help='Inspect registry ARM64 manifests and update config/images.lock.json.')
    args = parser.parse_args(argv)
    try:
        lock_path = ROOT / 'config/images.lock.json'
        if args.write:
            count = write_lock(service_references(), lock_path)
            print(f'UPDATED: {count} immutable images verified against ARM64 registry manifests in config/images.lock.json.')
            return 0
        count = check_lock(service_references(), json.loads(lock_path.read_text()), args.registry)
        print(f'PASS: {count} immutable images with ARM64 evidence' + (' rechecked against registries.' if args.registry else '.'))
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, config.ConfigError):
        print('Image validation failed: verify readable tag/digest, lock evidence and ARM64 registry availability. No configuration values were printed.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
