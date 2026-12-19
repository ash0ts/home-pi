"""Package the same reviewed bundle for transfer by an authorized personal device."""
import argparse
import hashlib
import io
import sys
import zipfile

from lib import first_boot as boot, spare_imager
from lib.config import ROOT, ConfigError, atomic_write, reject_root

SOURCES = ('lib/first_boot.py', 'lib/prior_install.py', 'lib/offline_card.py', 'lib/spare_imager.py', 'phone_setup.py')


def package(root, bundle):
    revision = boot.check_checkout(root)
    data = boot.check_bundle(root, bundle, revision)
    # Only tracked code from the reviewed tree, plus the single-branch bundle.
    files = {'lib/__init__.py': b'', 'revision': revision.encode('ascii'), boot.BUNDLE: data}
    members = {source: 'scripts/' + source for source in SOURCES}
    members[spare_imager.MANIFEST] = 'config/' + spare_imager.MANIFEST
    for source, relative in members.items():
        path = root / relative
        if path.is_symlink() or not path.is_file():
            raise boot.SetupError('Missing phone kit source.')
        content = path.read_bytes()
        if content.strip() != boot.git(root, 'show', f'{revision}:{relative}'):
            raise boot.SetupError('Unexpected phone kit source. Use the reviewed checkout.')
        files['__main__.py' if source == 'phone_setup.py' else source] = content
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, payload in files.items():
            archive.writestr(zipfile.ZipInfo(name), payload)
    return buffer.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    if args.dry_run:
        print('Would verify the reviewed checkout and local media bundle, then build local/homepi.pyz. No uploads.')
        return 0
    try:
        reject_root()
        folder = ROOT / 'local'
        path = folder / 'homepi.pyz'
        if folder.is_symlink() or path.is_symlink() or path.exists():
            raise boot.SetupError('Preserve an existing kit separately before building.')
        data = package(ROOT, folder / boot.BUNDLE)
        atomic_write(path, data)
        print('Private phone kit ready in local/homepi.pyz. No upload.')
        print('SHA-256  ' + hashlib.sha256(data).hexdigest())
        return 0
    except (boot.SetupError, ConfigError) as exc:
        print(str(exc), file=sys.stderr)
    except OSError:
        print('Cannot prepare the private phone kit. Check local storage.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
