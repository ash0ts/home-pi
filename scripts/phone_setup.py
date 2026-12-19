"""Portable owner tool. No arguments means read-only inspection of the running Pi."""
import argparse
import getpass
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import zipfile

from lib import first_boot as boot, prior_install as prior

PREVIEW = """Home Pi   /   Personal phone over SSH
No option       Check the running Pi for earlier settings. No account or service changes.
--old-card      Check an offline original card in a USB reader from a separate Pi OS Lite boot.
--prepare-spare  Use installed Imager on a trusted Pi 5 for a new raw USB drive. Explicit erase approval.
--setup         On the spare only, verify or copy the reviewed build and open the phone guide.
Never overwrite the original card. Use the Pi's Network Install with only a spare connected.
Offline preview. No device checks, writes or external commands."""


def check_spare(home):
    """An unknown installation never becomes a fresh destination after a failed probe."""
    report = prior.current(home)
    if prior.has_evidence(report):
        print(prior.describe(report))
        raise boot.SetupError('Possible prior setup. Keep this system intact and use a fresh spare.')


def setup(archive):
    home = Path(pwd.getpwuid(os.geteuid()).pw_dir)
    if Path.home() != home:
        raise boot.SetupError('Check the Pi account and its home directory.')
    boot.platform_check(home)
    root = home / 'home-pi'
    revision = archive.read('revision').decode('ascii')
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise boot.SetupError('Unexpected build. Check the original kit.')
    print('Home Pi   /   ' + revision[:7])
    if root.exists() or root.is_symlink():
        if (root.is_symlink() or (root / '.git').is_symlink()
                or not (root / '.git' / boot.BUNDLE).is_file()):
            raise boot.SetupError('Existing checkout. Run the check without --setup. Do not overwrite it.')
        boot.verify_pi(root, revision)
    else:
        check_spare(home)
        print('Only continue on a fresh spare with the original card safely put away.')
        if input('Type SPARE to copy the reviewed code to ~/home-pi: ') != 'SPARE':
            return
        if not shutil.which('git'):
            if input('Install Git from the configured OS repositories with sudo? [y/N] ').lower() != 'y':
                return
            check_spare(home)
            boot.remote('git', revision)
        check_spare(home)
        with archive.open(boot.BUNDLE) as stream:
            boot.transfer(home, root, revision, stream)
    if input('Open the phone guide on this verified Pi? [y/N] ').lower() != 'y':
        return
    boot.verify_pi(root, revision)
    os.chdir(root)
    os.execv('./pi', ['./pi', 'guide', '--from-phone'])


def main(argv=None):
    parser = argparse.ArgumentParser(prog='homepi.pyz', description=__doc__, allow_abbrev=False)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--old-card', action='store_true', help='Inspect an offline original in a USB reader.')
    options.add_argument('--prepare-spare', action='store_true', help='Write and verify a new raw USB spare on a Pi 5.')
    options.add_argument('--setup', action='store_true', help='Set up a fresh spare or resume this exact kit.')
    parser.add_argument('--dry-run', action='store_true', help='Preview the choices offline.')
    args = parser.parse_args(argv)
    if args.dry_run:
        print(PREVIEW)
        return 0
    if not args.old_card and not args.setup and not args.prepare_spare:
        return prior.main(['--summary'])
    try:
        if sys.platform != 'linux' or os.geteuid() == 0 or not all(
                s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)):
            raise boot.SetupError('Open a private terminal on the Pi as its regular owner.')
        if args.old_card:
            from lib import offline_card
            return offline_card.main()
        with zipfile.ZipFile(sys.argv[0]) as archive:
            if args.prepare_spare:
                from lib import spare_imager
                spare_imager.prepare(archive)
            else:
                setup(archive)
        return 0
    except (EOFError, KeyboardInterrupt):
        print('Paused. Check the Pi before resuming.')
        return 0
    except boot.SetupError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, getpass.GetPassWarning, zipfile.BadZipFile, subprocess.SubprocessError):
        print('Stopped. Verify the Pi login, storage and reviewed phone kit. Preserve existing files.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
