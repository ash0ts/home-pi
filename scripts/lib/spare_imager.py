"""Optional attended Pi Imager run for one newly inserted, unformatted USB spare."""
import base64
import getpass
import json
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import warnings

from lib.first_boot import SetupError

REFUSE = 'No safe blank USB target. Keep the original card intact. Use Network Install on a separate spare.'
CHANGED = 'Storage changed. Stop and verify the spare before trying again.'
MANIFEST = 'Home Pi 5.rpi-imager-manifest'


def _root_on_card(disks):
    roots = [(d.get('name'), d.get('type'), p.get('name'), p.get('type'))
             for d in disks for p in d.get('children', []) if p.get('mountpoints') == ['/']]
    return roots == [('mmcblk0', 'disk', 'mmcblk0p2', 'part')]


def classify(before, after):
    """The running system must be on the onboard card. No user-supplied device names."""
    if (not all(isinstance(d.get('name'), str) for d in before + after)
            or not _root_on_card(before) or not _root_on_card(after)
            or any(d.get('tran') == 'usb' or d['name'].startswith('sd') for d in before)):
        raise SetupError(REFUSE)
    added = [d for d in after if d['name'] not in {old['name'] for old in before}]
    if (len(added) != 1 or [d for d in after if d not in added] != before
            or len(after) != len(before) + 1):
        raise SetupError(CHANGED)
    disk = added[0]
    if (disk.get('type') != 'disk' or disk.get('tran') != 'usb' or not re.fullmatch('sd[a-z]', disk['name'])
            or disk.get('rm') is not True or disk.get('ro') is not False
            or not isinstance(disk.get('serial'), str) or not re.fullmatch('[a-zA-Z0-9_.-]{1,128}', disk['serial'])
            or type(disk.get('size')) is not int or not 16_000_000_000 <= disk['size'] <= 2_000_000_000_000
            or disk.get('children') or disk.get('fstype', True) or disk.get('pttype', True)
            or disk.get('mountpoints') not in ([None], [])):
        raise SetupError(REFUSE)
    return disk


def cloud_config(user, public_key, password_hash):
    # Imager v2 adds the cloud-config header. Retain only a canonical public key.
    key = re.fullmatch(r'ssh-ed25519 ([a-zA-Z0-9+/]{68})(?: [ -~]*)?', public_key)
    if not key or not base64.b64decode(key[1], validate=True).startswith(b'\0\0\0\x0bssh-ed25519\0\0\0\x20'):
        raise SetupError('Use your phone’s OpenSSH Ed25519 public key only.')
    if (user == 'root' or not re.fullmatch('[a-z][a-z0-9_-]{0,30}', user)
            or not re.fullmatch(r'\$6\$[a-zA-Z0-9./]{1,16}\$[a-zA-Z0-9./]{86}', password_hash)):
        raise SetupError('Check the new Pi username and password format.')
    return (f'hostname: "homepi"\nmanage_etc_hosts: true\nmanage_resolv_conf: false\n'
            f'user:\n  name: "{user}"\n  shell: /bin/bash\n  lock_passwd: false\n  passwd: "{password_hash}"\n'
            f'  ssh_authorized_keys:\n    - "ssh-ed25519 {key[1]}"\n  sudo: null\n'
            'ssh_pwauth: false\nruncmd:\n  - [ systemctl, enable, --now, ssh ]\n').encode('ascii')


def _password_hash():
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        value = getpass.getpass('New local Pi password for console and sudo (20–100 printable characters): ')
        if (not 20 <= len(value) <= 100 or not value.isascii() or not value.isprintable()
                or value != getpass.getpass('Confirm new password: ')):
            raise SetupError('Invalid or mismatched password. No image written.')
    return subprocess.run(['/usr/bin/openssl', 'passwd', '-6', '-stdin'], input=value + '\n', text=True,
                          capture_output=True, check=True, timeout=15).stdout.strip()


def _devices():
    result = subprocess.run(['/usr/bin/lsblk', '--bytes', '--json', '-o',
                             'NAME,TYPE,TRAN,SIZE,RM,RO,FSTYPE,PTTYPE,MOUNTPOINTS,SERIAL'],
                            capture_output=True, check=True, timeout=10)
    return json.loads(result.stdout)['blockdevices']


def _generation(disk):
    info = (Path('/dev') / disk['name']).lstat()
    seq = (Path('/sys/class/block') / disk['name'] / 'diskseq').read_text().strip()
    if not stat.S_ISBLK(info.st_mode) or not seq.isdecimal():
        raise SetupError(CHANGED)
    return seq, info.st_rdev


def _imager():
    for name in ('rpi-imager-cli', 'rpi-imager'):
        binary = Path('/usr/bin') / name
        if not binary.is_file():
            continue
        info = binary.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            break
        command = [str(binary)] + (['--cli'] if name == 'rpi-imager' else [])
        help_text = subprocess.run([*command, '--help'], capture_output=True, timeout=15).stdout
        if all(flag in help_text for flag in (b'--cloudinit-userdata', b'--sha256', b'--enable-writing-system-drives')):
            return command
    raise SetupError('A current system-installed Raspberry Pi Imager is required. Use Network Install on the spare instead.')


def prepare(archive):
    """Run only after explicit --prepare-spare selection, never from inspect or setup."""
    if not Path('/sys/firmware/devicetree/base/model').read_bytes().startswith(b'Raspberry Pi 5 '):
        raise SetupError('Use a trusted Pi 5 booted from its onboard microSD.')
    imager = _imager()
    image, = json.loads(archive.read(MANIFEST))['os_list']
    if (not re.fullmatch(r'https://downloads\.raspberrypi\.com/raspios_lite_arm64/images/'
                         r'raspios_lite_arm64-[0-9-]+/[0-9-]+-raspios-trixie-arm64-lite\.img\.xz', image['url'])
            or not re.fullmatch('[0-9a-f]{64}', image['extract_sha256'])):
        raise SetupError('Unexpected image manifest. Check the reviewed kit.')
    before = _devices()
    if not _root_on_card(before) or any(d.get('tran') == 'usb' for d in before):
        raise SetupError(REFUSE)
    print('Use only a trusted Pi. This writes Pi OS Lite 64-bit to an unformatted USB spare. '
          'SSH will use your phone key. Save the local password in your password manager.')
    user = input('New Pi username: ').strip()
    key = input('Phone SSH public key (ssh-ed25519 only, never a private key): ').strip()
    data = cloud_config(user, key, _password_hash())
    input('Connect only the empty USB spare to the Pi. Wait for detection, then press Return. ')
    disk = classify(before, _devices())
    seq = _generation(disk)
    target = '/dev/' + disk['name']
    print(f"Erase {target}   {disk['size']/1e9:g} GB   serial ending {disk['serial'][-6:]}   Pi OS {image['release_date']}")
    print('All data on that USB device will be lost. Verify the physical drive and leave it connected.')
    if input(f"Type ERASE {disk['name']} to approve this one write: ") != 'ERASE ' + disk['name']:
        return
    with tempfile.TemporaryDirectory(prefix='homepi-', dir='/dev/shm') as temp:
        path = Path(temp) / 'user-data'
        with tempfile.NamedTemporaryFile(dir=temp, delete=False) as f:
            f.write(data)
        Path(f.name).replace(path)
        subprocess.run(['/usr/bin/sudo', '-v'], check=True, timeout=90)
        if classify(before, _devices()) != disk or _generation(disk) != seq:
            raise SetupError(CHANGED)
        result = subprocess.run(['/usr/bin/sudo', '-n', '/usr/sbin/wipefs', '--no-act', '--json', '--output',
                                 'TYPE', target], capture_output=True, timeout=20, check=True)
        if json.loads(result.stdout).get('signatures') != [] or result.stderr:
            raise SetupError(REFUSE)
        if classify(before, _devices()) != disk or _generation(disk) != seq:
            raise SetupError(CHANGED)
        print('Writing and verifying the USB spare. Leave everything connected until Imager finishes.')
        try:
            subprocess.run(['/usr/bin/sudo', '-n', *imager, '--quiet', '--sha256', image['extract_sha256'],
                            '--cloudinit-userdata', str(path), image['url'], target],
                           check=True, timeout=3600, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (KeyboardInterrupt, OSError, subprocess.SubprocessError):
            raise SetupError('Unconfirmed USB write. Keep the system running, check Imager and treat the spare as incomplete.') from None
    print('Imager finished. Keep your original intact. Plan a clean shutdown and confirm USB boot support before swapping.')
