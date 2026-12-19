# Start from a personal phone

**Keep the original card intact.** The Pi connects to the router by Ethernet
and your phone uses home Wi-Fi. Leave router DNS, forwarding and VPN settings
unchanged. If anyone relies on the Pi for DNS, arrange an independent
fallback before any interruption.

**[Download the v2 phone kit](https://github.com/ash0ts/home-pi/releases/download/phone-kit-v2/homepi.pyz)**
and its [SHA-256 checksum](https://github.com/ash0ts/home-pi/releases/download/phone-kit-v2/SHA256SUMS).
Save both to Downloads on your personal phone. Run the kit on the Pi only.
Already connected by SSH? The [v2 release](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v2)
includes a command to download and verify the kit directly on the Pi.

**Already using Home Pi?** [Check the original](#check-first) before
[transferring the kit](#use-the-phone-kit). Keep the matching kit and
snapshot for recovery. The [original v1 release](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v1)
remains available. Follow the [update procedure](updates.md) for existing
installations. Never run a new kit over an existing setup as an upgrade.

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

1. Under **Assets** on the [v2 release](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v2),
   choose **homepi.pyz** and **SHA256SUMS**. Skip the source archives.
2. Use an SSH app with SFTP and local port forwarding. Connect to the Pi's
   Ethernet address as your regular user. Verify the SSH host key.
3. In SFTP, upload **homepi.pyz** from Downloads to your home folder on the
   Pi. Stop if a file already exists there. You can also use the download
   command on the release page directly in the Pi's SSH session.
4. In the Pi's SSH session, compare the full output hash with the SHA-256
   in your matching checksum file or on the corresponding release page.
   If it differs, stop before running the kit.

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
  and pin [Library](../modules/anime/README.md#one-bookmark) using the verified
  private address. On a phone-only install the guide performs the login
  checks on the Pi. Skip the separate Mac instructions.

## Read on the go

Once the new **Library** opens on your personal phone, add the verified
HTTPS address ending in `:8455/#read` to your home screen. Use your owner
login. Keep the projector on its separate playback login.

1. **At home** download a CBZ from a creator or store that offers one.
   Try **Read → Shortcuts** for sources. Choose **Import comic** and select
   the file. Use **Right to left** for manga or **Vertical scroll** for long
   strips. Tap **Save on Pi**, then the title. Wait for **Saved on Pi**
   before switching devices.
2. **Before the flight** tap **Save offline → Prepare flight PDF → Download
   PDF**. In Files, save to **On My iPhone** or local **Downloads** on Android.
   Check the first and last pages with airplane mode on and Wi-Fi off.
   Keep the original CBZ if you want the exact source file.
3. **After landing** reconnect to Tailscale. Use **Save offline → Back from
   a trip?** to enter your last PDF page. Local PDFs have no connection to
   your Pi. Anyone with the file can open it. Remove copies you no longer
   want from the phone, cloud sync and trash.

For a second [trusted personal device](access.md#another-personal-device),
allow just Library on 8455 and use the same bookmark. Tap the title there
to pick up the latest saved page. Phone, tablet and laptop can each save
their own offline copy. [File limits and chapter checks](../modules/anime/README.md#reading-on-a-phone)
cover the difference between a series link and a file.

## Talk to your Pi

With Library already tested, run **`./pi guide --from-phone --add chat`**
in the Pi checkout from your phone’s SSH app. Review the model download
and activation prompts. Reload **Library → Chat**. Closing the chat clears
its history. Chat works away from home with an internet connection and
Tailscale. It cannot answer offline on the plane. See [privacy, limits and
recovery](../modules/chat/README.md).

## Add one optional app from your phone

On a reviewed build that includes these options, finish Home on 443 and verify
device denials, capacity and an off-Pi restore first. The original v1 kit
predates these options. For an existing installation follow the [update
procedure](updates.md). Keep your original kit and the matching backup.

Choose one command in the Pi checkout over LAN SSH. Append `--dry-run` for
an offline preview. Neither app requires Media or Library.

| App | Add or resume | Temporary phone port → Pi port | Private HTTPS |
|---|---|---|---|
| [FreshRSS](../modules/reading/README.md) | `./pi guide --from-phone --add reading` | 18082 → 8082 | 8450 |
| [Home Assistant](../modules/home/README.md#private-enrollment-and-access) | `./pi guide --from-phone --add home` | 18123 → 8123 | 8451 |

1. Review the selected app. After startup, bind **both ends** of the temporary
   local forward to `127.0.0.1`. Use the local phone link from the guide.
   Pause on an unexpected account wizard. Resume with the same command.
2. For FreshRSS, use SQLite and form login. Disable anonymous access and APIs.
   Check retention and use the actual private HTTPS address as the base URL
   when enrolled. For Home Assistant, review the linked proxy instructions
   in a second phone SSH session. Trust only the exact bridge peer shown.
   If edited, restart Home Assistant alone and check the login again.
   The guide checks the gateway again before publishing. It never edits the
   application configuration.
3. Test the signed-out page, sign out and close the forward. Confirm the local
   link no longer opens. Back up the tailnet policy. Add **only** this app's
   HTTPS port to the phone grant and move it from deny to accept in the
   phone's TCP test. Keep the projector and all other clients denied. Keep
   8443, 8444 and direct backends closed. Run the policy tests, then approve
   only the listed route in the guide. Avoid unscoped `./pi access apply`.
4. Open the verified HTTPS bookmark and test a denied device. Check a saved
   article or the Home Assistant dashboard and WebSocket connection. Follow
   the chosen module's backup and restoration checks before relying on it.

**Different revisions after an update?** The guide checks every installed
service against the same reviewed build. A scoped Library update can leave
other services on prior revisions. Preserve their deployment records.
Use the app's manual plan, pull and enable steps from the Pi checkout,
then the same loopback forward and sign-in checks above. After reviewing
the policy use `./pi access enroll SERVICE`, `./pi access plan SERVICE`
and `./pi access apply SERVICE` with just `freshrss` or `home-assistant`.
Leave working DNS and remote access in place.

## Build a private kit

For local use only, from a clean reviewed `codex/media` checkout with its matching
`local/home-pi-media.bundle`, run `python3 -B scripts/pack_phone.py`.
It creates `local/homepi.pyz` at mode 0600 and prints its SHA-256. It
refuses to replace an existing kit. The build and the kit each support
`--dry-run`. This command includes the bundle's history and author metadata.
Keep locally built kits private.
