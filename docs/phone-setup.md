# Start from a personal phone

**Keep the original card intact.** The Pi connects to the router by Ethernet
and your phone uses home Wi-Fi. Leave router DNS, forwarding and VPN settings
unchanged. If anyone relies on the Pi for DNS, arrange an independent
fallback before any interruption.

**[Download the phone kit](https://github.com/ash0ts/home-pi/releases/download/phone-kit-v1/homepi.pyz)**
and save it to Downloads. Run it on the Pi only.
[Check the original](#check-first) before [transferring the kit](#use-the-phone-kit).

## Check first

- **Pi already running?** Leave it running. Find its Ethernet address in
  your router’s device list. Join the same trusted network on your phone.
  Use a personal SSH app with the original login and verify the host key.
  If you cannot verify the Pi, stop. Avoid resetting SSH or signing up again.
- **Pi off?** Earlier installations may start old services and Watchtower
  on boot. Keep it off. With power disconnected,
  label the original card and set it aside. Use [a spare](#boot-the-spare).
  If preserving every byte matters, get a write-blocked backup first.

From an already open Bash session on the original Pi, a quick check needs
no upload. This lists fixed names only. No results can also mean another
directory, an inaccessible folder or a different login.

```sh
ls -d ~/home-pi/{.env,docker-compose.yml,docker-compose.yaml,pihole/etc-pihole,tailscale/var-lib,uptime-kuma/data,speedtest-tracker/config} /etc/mullvad-vpn 2>/dev/null
```

**Never rerun the old setup script.** It could print private settings.
Check your password manager and [Tailscale Machines](https://login.tailscale.com/admin/machines)
for the previous Pi. Use the existing [Mullvad account](https://mullvad.net/en/account)
if you have one. A directory cannot prove a valid login. Keep the original
Tailscale state, Pi-hole data, Kuma database and Speedtest encryption key
together. Do not duplicate a node identity onto another running system.
Use a separate WireGuard device for Media. Keep credentials out of chat.

## Use the phone kit

For an untouched original, use the no-upload check above or
[check offline](#inspect-the-original-offline). For a new installation,
[boot the spare](#boot-the-spare) first.

1. On your phone, open the [release](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v1).
   Under **Assets**, save **homepi.pyz** to Downloads. Skip the source archives.
2. Use an SSH app with SFTP and local port forwarding. Connect to the Pi's
   Ethernet address as your regular user. Verify the SSH host key.
3. In SFTP, upload **homepi.pyz** from Downloads to your home folder on the
   Pi. Stop if a file already exists there. You can also use the download
   command on the release page directly in the Pi's SSH session.
4. In the Pi's SSH session, compare the full output hash with the SHA-256
   on the release page. If it differs, stop before running the kit.

```sh
sha256sum ~/homepi.pyz
```

The release contains one snapshot of the public source. Keep the file
and its snapshot ID for recovery. Its ID differs from the source commit
because the snapshot omits the original commit history.

Choose just the operation you need. Running the kit without an option
checks known paths on the **currently booted** system. It reads file
metadata, never the private settings. It does not call Docker, restart
services, log in, write an image or decide that a drive is blank.

```sh
python3 -I -B ~/homepi.pyz
```

If the check finds old data, stop before setup. Save the original storage
and follow [existing installations](setup.md#existing-installations) and
[recovery](recovery.md). Back up and prove a restore before any migration.
Newer checkouts also include the standalone
[inspection script](../scripts/lib/prior_install.py). Run it with
`python3 -I -B scripts/lib/prior_install.py --summary` from a trusted checkout.

## Boot the spare

**For a spare microSD or a factory-formatted USB drive**, use
[Raspberry Pi Network Install](https://www.raspberrypi.com/documentation/computers/imager.html#launch-network-install).
You need a compatible bootloader, Ethernet with internet, a USB keyboard
and a temporary display. A Pi 5 micro-HDMI cable to the projector works.

1. With the Pi off and the original safely removed, attach **only the spare**.
   Connect Ethernet, keyboard and display. Hold **Shift** while powering on.
2. In Imager choose **Pi 5 → Raspberry Pi OS Lite (64-bit)**. Check the spare’s
   capacity. Writing erases the entire selected drive. Set hostname `homepi`,
   save a new user and strong local password, and enable SSH with your
   personal phone’s public key. Keep the private key on your phone.
3. Verify and reboot. Check the Pi’s address again. Verify the new SSH
   fingerprint directly on the console before trusting a changed host key.
   The projector can return to Wi-Fi after setup.

On an authorized personal computer or Pi desktop, open the
[Imager preset](../config/Home%20Pi%205.rpi-imager-manifest) with Imager v2.
It limits the choices to Pi 5 and the reviewed Lite 64-bit image. You
still select the spare, customize SSH and approve the write.

### Optional automated USB preparation

Use this only on an **already running, trusted Pi 5** booted from its
onboard microSD, with a current system-installed Raspberry Pi Imager CLI.
Leave USB storage disconnected until prompted. If the old system is
untrusted or offline, use Network Install instead.

```sh
python3 -I -B ~/homepi.pyz --prepare-spare
```

The kit asks for a new username, an OpenSSH Ed25519 **public** key and
a hidden local password. It prepares `homepi` with key-only SSH. Imager
uses the reviewed Lite image, its extracted SHA-256 and write verification.
Protect the resulting drive because first-boot settings contain the password hash.

Only one newly inserted, identifiable, removable **raw USB** drive from
16 GB to 2 TB is eligible. A drive with a partition or detected signature,
even an empty formatted one, is refused. Absence of signatures cannot
prove emptiness. Check the device, serial ending and capacity before
typing the requested erase phrase. Keep devices connected throughout.
The kit never selects the onboard microSD or disables Imager’s system
drive protection. Interrupted writes require inspection. Do not retry
blindly. Confirm USB boot support before a planned, clean shutdown.
Disconnect power before removing and storing the original card.

## Inspect the original offline

Boot **the spare** into trusted 64-bit Raspberry Pi OS Lite. Leave the old
card out. Confirm automatic mounting is off. Use only your own, undamaged
card and a removable USB reader connected to the Pi. A hardware write
blocker offers stronger protection against other software.

```sh
python3 -I -B ~/homepi.pyz --old-card
```

Enter the old username and connect the reader **only when asked**. The
checker requires a nominal 256 GB USB card, an unmounted FAT boot partition,
an unmounted ext4 root and a kernel media-change counter. After your
confirmation it uses sudo for fixed, read-only [debugfs](https://manpages.debian.org/trixie/e2fsprogs/debugfs.8.en.html)
metadata checks. It never mounts the card, replays its journal or executes
its code. Stop if the layout is unexpected, mounted, or the check fails.
Shut the spare down normally before removing the reader. The report is
neither a backup nor a migration.

## Set up the spare from the phone

After the original is safely put away, use this on the fresh spare.
Reopen the same kit to resume its verified installation.

```sh
python3 -I -B ~/homepi.pyz --setup
```

Confirm **SPARE** only after verifying which drive booted. The guide
keeps software installation, startup and sign-in separate. A different
checkout, previous setup or incomplete check needs review. With this
exact checkout already installed, the equivalent guide command is
`./pi guide --from-phone`.

- In your phone’s SSH app use temporary **local** forwards bound only to
  `127.0.0.1`. Forward phone port 13001 to Pi `127.0.0.1:3001` and
  18081 to Pi `127.0.0.1:8081`. Verify Kuma and Pi-hole, complete the
  DNS check, sign out and close both forwards. Do not expose these on LAN.
- Back up and review your Tailscale policy. Adapt the
  [phone-only example](../config/tailscale-phone-policy.example.json)
  with real Tailscale IPv4 addresses and your account. Tag only this Pi.
  Start with phone → Home on 443. Omit projector rules until pairing and
  move unopened ports from accept to deny in tests. Remove overlapping
  broad grants. Keep admin ports 8443 and 8444 closed. LAN SSH still
  grants powerful administrative access. Lock the phone and protect its key.
- Confirm denied devices and a restore drill. Add phone queue 8453, projector
  playback 8454 and phone Library 8455 one at a time. Test each boundary
  before the next grant. Follow the [playback checks](../modules/media/README.md#before-regular-use)
  and [Library instructions](personal-setup.md#5-open-your-library-on-the-phone).

### Build a private kit

For local use only, from a clean reviewed `codex/media` checkout with its matching
`local/home-pi-media.bundle`, run `python3 -B scripts/pack_phone.py`.
It creates `local/homepi.pyz` at mode 0600 and prints its SHA-256. It
refuses to replace an existing kit. The build and the kit each support
`--dry-run`. This command includes the bundle's history and author metadata.
Keep locally built kits private.
