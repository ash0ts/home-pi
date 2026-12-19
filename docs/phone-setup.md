# Start from a personal phone

**Leave the original microSD intact.** If the Pi is off, unplug power, label
the card and put it away. If the Pi is running, [check it first](#check-first).
Leave router DNS, VPN and port forwarding unchanged. Arrange a fallback before
interrupting any Pi that others rely on for DNS.

| What you have | Where to start |
| --- | --- |
| Pi 5, blank spare and personal phone | [Boot the spare](#boot-the-spare) → [verify the kit](#use-the-phone-kit) → [set up Home](#set-up-the-spare-from-the-phone) |
| Running Home Pi | [Check the installation](setup.md#existing-installations) or [update a phone kit](updates.md#from-a-phone-kit). Never install a new kit over it. |
| The same spare, partway through setup | [Resume with the matching kit](#set-up-the-spare-from-the-phone). |
| Working Library | [Watch](../modules/anime/README.md#one-bookmark) · [Read offline](#read-on-the-go) · [Add Chat](#talk-to-your-pi) |

You only need a display for Network Install and the first login check.
The Pi can stay by the router. Your projector plays over Wi-Fi.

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

## Boot the spare

Gather the Pi 5, its power supply, **one blank spare**, Ethernet, a USB
keyboard and mouse, and a temporary display with a micro-HDMI cable.
Use your personal phone on home Wi-Fi. Choose an SSH app with local
port forwarding. SFTP is useful if you prefer transferring the kit.

1. **Prepare the phone.** Generate a personal Ed25519 key in the SSH app.
   Find its **public** key. The private key stays on the phone. Keep a
   second way to log in, such as the local console.
2. **Start [Network Install](https://www.raspberrypi.com/documentation/computers/imager.html#launch-network-install).**
   With power disconnected and the original removed, attach only the spare,
   Ethernet to the router, keyboard, mouse and display. Hold **Shift** while
   powering on until Network Install starts. If it never appears, check the
   bootloader requirements before trying another method.
3. **Write the spare.** Choose **Pi 5 → Raspberry Pi OS Lite (64-bit)** in
   Imager. Set a hostname, a new username and a strong local password.
   Enable SSH with public key authentication and enter the phone's full
   public key. Check the target capacity before approving the erase. Let
   Imager verify the write and boot the spare.
4. **Verify the Pi.** Sign in on the display with your new local account.
   Run the two commands below. Match the Ethernet address with your router
   and compare the **ED25519** fingerprint to the one in the phone's SSH
   app. Stop on a mismatch. Connect as the same regular user. Keep the
   display available until you know the phone can reconnect.

```sh
hostname -I
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

Other options include the [Imager preset](../config/Home%20Pi%205.rpi-imager-manifest)
on a personal computer with Imager v2, or [raw USB preparation](#optional-automated-usb-preparation)
on an already trusted, running Pi. Neither is required for Network Install.

## Use the phone kit

Run commands in the phone's **SSH session on the Pi**. Stop if `~/homepi.pyz`
already exists until you identify which kit it is. Choose one transfer method.

- **Direct on the Pi** — use the download and verification command on the
  [public v3 release](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v3).
- **Through the phone** — download [homepi.pyz](https://github.com/ash0ts/home-pi/releases/download/phone-kit-v3/homepi.pyz)
  and [SHA256SUMS](https://github.com/ash0ts/home-pi/releases/download/phone-kit-v3/SHA256SUMS)
  to your phone. Use SFTP to put `homepi.pyz` in your Pi user's home folder.
  Skip the GitHub source archives.

Run `sha256sum ~/homepi.pyz`. Compare all 64 characters with the matching
release checksum. **Stop if they differ.** Keep the kit and its checksum
for recovery. [v1](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v1)
and [v2](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v2) remain
available for their original installations.

On a fresh spare, run the read-only check first.

```sh
python3 -I -B ~/homepi.pyz
```

It checks known paths on the **booted system** without reading credentials
or calling Docker. **Possible prior setup** means stop, preserve the drive
and use [inventory](setup.md#existing-installations) and [recovery](recovery.md).
Even if the check finds nothing, another account, directory or disk may
hold data. To check the
card you put away, use the [separate offline procedure](#inspect-the-original-offline).

## Set up the spare from the phone

Have a password manager, a second way into the Pi and a destination for
[backups](recovery.md) ready. With the original safely put away, run
this command on the fresh spare. Use the **same file and command** to resume.

```sh
python3 -I -B ~/homepi.pyz --setup
```

1. **Install.** On first use, confirm `SPARE` only after checking which drive
   booted. Approve packages, configuration, image downloads and startup
   separately. Save the new Pi-hole password you enter at the hidden prompt.
2. **Sign in.** On the phone use your personal Tailscale account with MFA.
   Enable MagicDNS and HTTPS. For a new Pi only, create a [single-use key](https://login.tailscale.com/admin/settings/keys)
   with **Reusable** and **Ephemeral** off. Paste it only at the hidden
   prompt. Verify the Pi's name in Machines before saving it.
3. **Check both logins.** In the SSH app add the two temporary **local**
   forwards below. Bind both ends to `127.0.0.1`. Open the links on the phone,
   create or verify the Kuma account and test Pi-hole. Follow the guide's
   [DNS test](diagnostics.md#functional-dns-probes) using a harmless name you
   control. Sign out, close both forwards and verify both links stop working.

| Phone browser | Forward to on the Pi |
| --- | --- |
| Kuma · `http://127.0.0.1:13001/` | `127.0.0.1:3001` |
| Pi-hole · `http://127.0.0.1:18081/admin/` | `127.0.0.1:8081` |

4. **Allow Home only.** Save a private copy of your Tailscale policy. The
   [phone policy](../config/tailscale-phone-policy.example.json) shows the
   **finished** setup. Use your account and real Tailscale IPv4 addresses.
   Tag only this Pi. Start with phone → **443**. Omit the projector until
   pairing, move unopened ports from accept to deny in the tests and remove
   overlapping broad grants. Keep **8443 and 8444** closed for every device.
   Run the policy tests before approving the link.
5. **Pause at Optional Media.** Save the Home link, press Return at the
   yes/no prompt and end the LAN SSH session before turning Wi-Fi off.
   Open Home over cellular with Tailscale on. Verify another device is
   denied and both admin pages stay closed. Rejoin home Wi-Fi and check
   that you can reconnect over SSH. You can stop here. Complete an
   [off-Pi restore drill](recovery.md#prove-application-recovery-and-prepare-cutover)
   before adding apps.

### Add playback and Library

First [check Kodi and Tailscale on the projector](../modules/media/README.md#1-check-the-projector).
[Prepare a separate Mullvad device and two passwords](../modules/media/README.md#2-prepare-two-logins-on-the-pi).
Resume with `python3 -I -B ~/homepi.pyz --setup` on the Pi. The guide runs
the login checks. Skip the Mac commands. Approve each grant only after its
policy tests pass.

| Step | Allow | Check before continuing |
| --- | --- | --- |
| Queue | Phone → **8453** | Sign in as `owner`. Keep this login off the projector. |
| [Kodi](../modules/media/README.md#5-connect-kodi-over-wi-fi) | Projector → **8454** only | Pair Tailscale, use `player` in Kodi and complete the [tunnel, denial and playback tests](../modules/media/README.md#before-regular-use). |
| [Library](../modules/anime/README.md#one-bookmark) | Phone → **8455** | Use `owner`, pin Library and verify the projector cannot open it. |

### Resume or find a missing link

In a new SSH session, enter the kit's checkout to find the verified
addresses and Kodi fields.

```sh
cd "$HOME/home-pi" && ./pi access bookmarks
```

Use `./pi doctor --summary` for a problem. See [Docker access](setup.md#requirements)
if the new terminal lacks permission. On the same verified build,
`./pi guide --from-phone` reopens phone setup. Plain `./pi guide` assumes a
Mac and offers admin routes. Never repeat `./pi start` to fix sign-in.

## Read on the go

Once the new **Library** opens on your personal phone, add the verified
HTTPS address ending in `:8455/#read` to your home screen. Use your owner
login. Keep the projector on its separate playback login.

1. **At home** download a CBZ from a creator or store that offers one.
   **Read → Shortcuts** lists sources. In **Read**, choose **Import comic**
   and select the file. Use **Right to left** for manga or **Vertical scroll** for long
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

With Library already tested, use your phone’s SSH app on home Wi-Fi.

```sh
cd "$HOME/home-pi" && ./pi guide --from-phone --add chat
```

Review the model download and activation prompts. Reload Library and tap
**Chat**. Closing the chat clears its history. Chat works away from home with an internet connection and
Tailscale. It cannot answer offline on the plane. See [privacy, limits and
recovery](../modules/chat/README.md).

## Add one optional app from your phone

Finish Home on 443 and verify device denials, capacity and an off-Pi restore
first. If you have v1, [review the upgrade](updates.md#from-a-phone-kit)
before using these options.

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

**Guide stopped on a custom selection or mixed revisions?** Phone setup
supports the standard installation with Media, Library, Chat, FreshRSS
and Home Assistant. Other selections need the manual procedure. The guide
checks every installed service against the same reviewed build. A scoped
Library update can leave other services on prior revisions. Preserve their
deployment records.
Use the app's manual plan, pull and enable steps from the Pi checkout,
then the same loopback forward and sign-in checks above. After reviewing
the policy use `./pi access enroll SERVICE`, `./pi access plan SERVICE`
and `./pi access apply SERVICE` with just `freshrss` or `home-assistant`.
Leave working DNS and remote access in place.

## Optional automated USB preparation

Use this only on an **already running, trusted Pi 5** booted from its
onboard microSD, with a current system-installed Raspberry Pi Imager CLI.
[Transfer and verify the kit](#use-the-phone-kit) on that Pi. Leave USB
storage disconnected until prompted. If the old system is untrusted or
offline, use [Network Install](#boot-the-spare) instead.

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
Disconnect power before removing and storing the original card. After
booting the spare, verify its new SSH fingerprint at the console, then
[transfer the kit to that drive](#use-the-phone-kit).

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
an inventory only. Preserve the card and [plan recovery](recovery.md) if
you find an earlier installation.

## Build a private kit

For local use only, from a clean reviewed `codex/media` checkout with its matching
`local/home-pi-media.bundle`, run `python3 -B scripts/pack_phone.py`.
It creates `local/homepi.pyz` at mode 0600 and prints its SHA-256. It
refuses to replace an existing kit. The build and the kit each support
`--dry-run`. This command includes the bundle's history and author metadata.
Keep locally built kits private.
