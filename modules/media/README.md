# Watch over Wi-Fi

Leave the Pi plugged into the router. It runs [TorrServer](https://github.com/YouROK/TorrServer/releases/tag/MatriX.152)
through a dedicated Mullvad tunnel. Add a magnet on your phone, then use
the projector remote to open **Kodi → Favourites → Home Pi**. The projector
plays the file directly over a private Tailscale connection. Your phone
can disconnect. No casting, HDMI cable or Kodi installation on the Pi is
needed for this setup.

**Using a personal phone?** Follow the [phone guide](../../docs/phone-setup.md)
through **Optional Media**. Read steps 1 and 2 below to prepare your apps
and credentials. The guide runs the setup and login checks on the Pi.
Skip the manual commands in steps 2–4. At pairing, follow [step 5](#5-connect-kodi-over-wi-fi)
with the [phone-only policy](../../config/tailscale-phone-policy.example.json).
Let the guide publish each approved route once. Complete the
[playback checks](#before-regular-use) before adding Library.

| Device | Login | Allowed media destination |
| --- | --- | --- |
| Personal phone | `owner` | Media queue on **8453**, optional Library on **8455** |
| Projector | `player` | Kodi playback on **8454** only |

For a trusted personal Mac, use the [one-owner checklist](../../docs/personal-setup.md)
and manual steps below. On a running Pi, first confirm core health,
[recovery](../../docs/recovery.md) and independent management. Leave router
DNS unchanged. Media starts disabled. You install Kodi, pair devices and
review network rules yourself.

## 1. Check the projector

Connect the Android TV projector to home Wi-Fi. Try 5 GHz where coverage
is good. On the projector, use Google Play
to install [Kodi](https://kodi.tv/download/android/) and [Tailscale](https://tailscale.com/docs/install/android).
Wait to pair Tailscale until step 5. If your region or firmware lacks either
app, keep the queue private. The [HDMI fallback](#optional-hdmi-fallback)
works without installing apps on the projector.

**Already running an older version?** Preserve the original keys and queue.
Read the [migration procedure](../../docs/release-snapshots.md) before changing
the checkout. For local HDMI, move Kodi's WebDAV port from 8090 to 8091.
Use a matching [backup and reviewed update](../../docs/updates.md) for the
whole media module. Check both loopback targets using
`./pi access plan media-gateway torrserver` and check the running services
with `./pi doctor --services media-vpn torrserver media-gateway --summary`.
Skip initial setup and enablement. Resume at the login tests below.
An existing queue enrollment leaves the TV route off.

## 2. Prepare two logins on the Pi

Use your password manager to make **two different passwords** of 16–128
printable ASCII characters with no leading or trailing spaces.
Use a long, easy-to-type passphrase for the player. Generate a **new**
[Mullvad WireGuard device](https://mullvad.net/en/help/why-wireguard)
in your active account. Keep the existing browser device. From the new config,
use the interface private key and only its IPv4 address ending in `/32`.
Do not use the server public key, the DNS address or the entire config file.

**Manual setup.** In a private, interactive SSH session as the checkout owner,
run these from the project directory. Have the password manager ready.
The prompts hide input.

```sh
python3 -B modules/media/setup.py --dry-run
python3 -B modules/media/setup.py
./pi plan --enable media
```

The helper uses the existing project UID/GID and OpenSSL. It writes the private
key and two password hashes in separate mode-0600 files under `local/` and
appends the paths and address to the private project configuration.
[Example settings](.env.example) show the names. It refuses existing media
settings or state. Use [password rotation](#change-a-media-password) for a reset. If returning to a
disabled installation, follow [re-enable](../../docs/access.md#return-a-disabled-app-to-service).
Keep logins and configuration out of chat, shell history and screenshots.

## 3. Start only media

After reviewing the plan, run on the Pi as the same owner.

```sh
./pi pull media
./pi enable media
./pi doctor --services media-vpn torrserver media-gateway --summary
```

The queue stays on the Pi until enrollment. A pending private route can show
`NEEDS_CONFIGURATION`. Investigate a failed container or local probe before
continuing. Do not start the entire household stack again.

**Test both logins.** In another terminal on the Mac, replace
`USER@PI` with the working SSH login and address.

```sh
ssh -N -L 127.0.0.1:18090:127.0.0.1:8090 -L 127.0.0.1:18091:127.0.0.1:8091 USER@PI
```

Visit `http://127.0.0.1:18090/` on the laptop. Expect a login prompt before
the queue. Use **owner** and its password. In a fresh private window,
**player** must be denied here. In a second Mac terminal run the following.
Enter the password for the indicated login privately when prompted.

```sh
curl --user player -sS -o /dev/null -w '%{http_code}\n' -X PROPFIND -H 'Depth: 1' http://127.0.0.1:18091/dav/
curl --user owner -sS -o /dev/null -w '%{http_code}\n' -X PROPFIND -H 'Depth: 1' http://127.0.0.1:18091/dav/
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18091/
curl --user player -sS -o /dev/null -w '%{http_code}\n' -X PROPFIND -H 'Depth: 1' http://127.0.0.1:18090/dav/
```

Expect **207** for the player folder, **401** for the owner on that folder,
**404** for the queue on the playback port and **404** for the folder on
the owner port even with the player password.
Stop if any result differs. Close the tunnel with Ctrl+C. Keep the queue empty
until the VPN checks below.

## 4. Open the queue on your phone

Complete the [personal policy review](../../docs/personal-setup.md#3-sign-in-on-your-own-devices)
first. Restrict port **8453** to the Mac and phone. In the Pi SSH session,
review the plan before applying it.

```sh
./pi access enroll media-gateway
./pi access plan media-gateway
./pi access apply media-gateway
./pi access bookmarks
```

With Tailscale on, open **Media queue** on the phone. Reject certificate
warnings. Sign in as **owner** and save the bookmark privately beside
**Home**. If a link from another site returns **403**, open the verified
address directly in your browser. The shared Homer page omits both media
endpoints.

## 5. Connect Kodi over Wi-Fi

1. **Phone or personal Mac.** Before pairing, check the effective Tailscale
   rules. A broad account grant could give a newly paired TV admin access.
   Use the [phone-only example](../../config/tailscale-phone-policy.example.json)
   or the [Mac and phone example](../../config/tailscale-personal-policy.example.json).
   Leave the projector rules out until paired. Preserve your LAN SSH session.
2. **Projector.** Open Tailscale, allow its VPN connection and choose **Log in**.
   Scan the [QR code](https://tailscale.com/docs/features/access-control/device-management/how-to/set-up-qr-code)
   with your trusted phone. Alternatively enter the displayed code on your Mac
   under **Machines → Add device → Client device → Android → Input code**.
   Confirm the device privately. Leave exit nodes off.
3. **Phone or personal Mac.** Find the new device in Machines. Add the example's `projector`
   alias using its actual [Tailscale IP](https://tailscale.com/docs/reference/syntax/policy-file#hosts),
   along with the projector grant and tests. Allow only **TCP 8454** to
   this Pi. Check that the queue, Home, SSH and admin ports are denied.
   Tailscale rules do not restrict ordinary LAN traffic.
4. **Pi SSH session.** In the phone guide, approve only the tested playback
   route and use the printed bookmarks. For manual setup, run the commands
   below. The service name `torrserver` selects the gateway's read-only
   WebDAV port. The raw application stays inside the VPN namespace.

```sh
./pi access enroll torrserver
./pi access plan torrserver
./pi access apply torrserver
./pi access bookmarks
```

5. **Kodi.** Choose **Videos → Files → Add videos → Browse → Add network
   location**. Select the protocol first, then copy the **Kodi playback**
   fields from the private bookmarks. Enter the password separately.

| Field | Value |
| --- | --- |
| Protocol | [WebDAV server (HTTPS)](https://kodi.wiki/view/Sources.xml/Types#WebDAV) |
| Server address | Full Pi name ending in `.ts.net`, without `https://`, port or path |
| Remote path | `dav/` |
| Port | `8454` |
| Username | `player` |
| Password | The player password only |

Name the source **Home Pi**, choose content **None** and add it to Favourites.
An existing **Anime** favourite already covers all categories. Keep it or rename
it in Kodi. The address and player login stay the same.
An empty list is expected. Keep certificate checking on. If Kodi cannot
connect, check Tailscale on the TV, the device alias, full hostname and
port. Never substitute `127.0.0.1` on the projector. Turn off unnecessary
[thumbnail extraction](https://kodi.wiki/view/Settings/Media/Videos) to avoid
opening every episode while browsing.

**Privacy in the room.** Anyone using an unlocked Kodi profile can watch.
Set a PIN under **Settings → Interface → [Master lock](https://kodi.wiki/view/Settings/Interface/Master_lock)**,
return to the main menu, then reopen Master lock and enable **Ask for master
lock code on startup**. Exit Kodi when finished. Standby can resume a session.
The PIN protects the interface only. Keep the owner password and Mullvad
configuration off the projector.

## Before regular use

- [ ] Test the TV can list the folder, that it cannot reach the owner
  queue and that the phone cannot reach playback. Check direct LAN ports
  8090 and 8091 are unreachable from other devices. Disable Tailscale on
  the TV and verify a new folder request fails, then reconnect it.

- [ ] In an isolated test environment with independent management, verify the
  [VPN failure checks](../../docs/browser-vpn.md#live-acceptance) **inside
  TorrServer** using an authorized test torrent and controlled endpoints.
  Check the peer-observed address, trackers, DHT and fresh DNS lookups. Test
  startup with invalid credentials, actual tunnel loss, process failure, reboot
  and recreation. Confirm both consumers use the current media VPN namespace
  and no direct ISP IPv4, IPv6 or DNS fallback occurs. A healthy container
  and continuing buffered playback prove neither safety nor a leak.
- [ ] On your phone add one permitted magnet and save it in the queue.
  Refresh **Home Pi** in Kodi, open the category and pick the episode. Test
  captions, position changes and playback before the file completes.
  Use a release you have permission to share. BitTorrent can upload too.
  Try 1080p, Japanese audio and [ASS subtitles](https://kodi.wiki/view/Settings/Player/Subtitles)
  first. Test HEVC and 10-bit H.264 separately. The Pi does no transcoding.
  A quiet swarm or weak Wi-Fi can stall playback. [Mullvad has no incoming port forwarding](https://mullvad.net/en/blog/2023/5/29/removing-the-support-for-forwarded-ports).
  Do not open router ports to compensate.
- [ ] Check Pi-hole latency, RAM, swap, free space, heat and storage writes
  during playback. Use the memory cache for one stream initially. Keep disk
  caching, UPnP, DLNA and public sharing off. Do not assume a large library fits.
  Check the [capacity guide](../../docs/operations.md#retention-and-capacity).
- [ ] Test a scoped backup, restore and disable/re-enable. Verify unchanged
  core and browser identities and working private access. Record dated results
  only in ignored `local/`. No live checks are established by this guide.

## Optional phone library

After the checks above, add [Library](../anime/README.md) on **8455** with
the same owner login. Follow anime or save a movie or TV show and turn on
**Automatic releases**. Review a match and tap **Send to queue**. Refresh
the same Kodi favourite. Movies go to `movie`, anime and TV to `tv`.
Existing queue entries keep their original category.

The same bookmark also opens [Read and Home](../anime/README.md#one-bookmark)
and optional [Chat](../chat/README.md). Keep these on personal devices.
Use `./pi backup anime` to cover Media and Library together.

## How the boundary works

The [module](compose.yaml) shares one dedicated [Gluetun network namespace](https://github.com/qdm12/gluetun-wiki/blob/main/setup/connect-a-container-to-gluetun.md).
TorrServer waits for VPN health at every launch. The [firewall](https://github.com/qdm12/gluetun-wiki/blob/main/faq/firewall.md)
is responsible for tunnel loss while running. IPv6 is disabled in that namespace.
The local resolver points to Gluetun. Applications can try other resolvers, so
verify traffic independently. This tunnel does not cover Kodi, phone searches,
the projector, the rest of the Pi or the existing browser module.

The [gateway](nginx.conf) listens on separate queue and playback ports
published only on Pi loopback. The raw service is private to the container
namespace. Open the queue at its bookmarked HTTPS root in a current browser.
The owner can sign in there. API requests require the browser's
`Sec-Fetch-Site: same-origin` header and only the queue UI's listed POST
routes can change state. If a privacy tool strips this header, requests
fail closed. Check the browser and private route before retrying. The player
can list the dedicated [WebDAV tree](https://github.com/YouROK/TorrServer/blob/MatriX.152/server/torrfs/webdav/webdav.go)
and read supported videos and subtitle files. Avoid untrusted playlists, add-ons
and downloads. Gateway request logs and TorrServer container logs are disabled.
The app database can contain private links and viewing history. Direct
playback uses Kodi's decoder. Read-only files mask the bundled FFmpeg and
ffprobe executables. Keep them disabled while the [package issue](../../docs/image-review.md)
remains open.

**Recovery.** `./pi backup media` includes the stopped writer's entire
`torrserver/config` directory and the active Compose secrets. Memory buffers
and temporary files are disposable. Protect the local Kodi profile and saved
player credential separately. Restore into [quarantine](../../docs/recovery.md)
without external network access or the live VPN identity. Check full-backup
coverage after enabling. Use a matching backup, configuration and all three
pins together for [updates and rollback](../../docs/updates.md).

**Remove just the projector.** Run `./pi access remove torrserver`, then
`./pi access unenroll torrserver`. Remove the projector grant, alias and
tests, revoke the TV in Tailscale and delete the saved source and credentials
in Kodi. Recheck the phone queue. If a device is lost, revoke access immediately
and review the [recovery procedure](../../docs/recovery.md#when-a-phone-or-the-pi-is-lost).

**Remove the module.** Close Kodi. Disable selected modules in dependency
order with `./pi disable chat`, `./pi disable anime`, then `./pi disable media`.
Skip any module you never enabled. Disabling Media removes
both owned routes and stops only the module. Keep its state and secrets for return.
For retirement remove the bookmark and Kodi source, then retire only the
dedicated media device after confirming the recovery plan.

## Change a media password

1. Revoke any lost device immediately. Withhold access from other clients
   while you work. Keep independent SSH access. Finish any [interrupted
   update](../../docs/updates.md) first. Confirm all selected Media and Library
   services are running at the checked-out image and release pins.
2. Back up the running setup with `./pi backup anime` if Library is enabled,
   otherwise use `./pi backup media`. Keep the original snapshot private.
   Close Kodi and pause queue use. Expect a brief playback interruption.
3. In a private interactive SSH terminal as the checkout owner, choose one
   role. Replace `owner` with `player` on both lines to change only Kodi's
   login. Use a fresh password from your password manager.

   ```sh
   python3 -B modules/media/setup.py --rotate-password owner --dry-run
   python3 -B modules/media/setup.py --rotate-password owner
   ./pi recreate media
   ./pi doctor --summary
   ```

4. The file change leaves the other password and WireGuard key alone.
   **Old credentials can still work until recreation succeeds.** Recreation
   includes Library when selected. Keep access restricted if a command fails.
   Use fresh sessions to check that the old login fails and its replacement
   works on the intended listeners. Check the unchanged role and confirm the
   owner cannot play through 8454 and the player cannot manage 8453 or 8455.
   Update the saved login only where needed, including Kodi for `player`.
5. Repeat the scoped backup and verify it before reopening access. A restore
   of an earlier snapshot can bring back an old password. Test restores in
   isolation and rotate again before connecting a restored installation.

## Emergency stop

If a credential file has unsafe permissions or the normal disable command
cannot validate the configuration, run `./pi stop-media`. It checks the local
project, checkout and service identities before stopping Anime, the queue,
playback and their dedicated VPN. Use `./pi stop-media --anime-only` to leave
the queue and playback running. Both stop the whole owner Library, including
Read, Home and the Chat interface. A separate Chat model process can remain
running. This requires a readable project name and
Docker access. Check for a successful stop. A missing match cannot prove
the intended project stopped. The command leaves data, module choices,
private routes, DNS and Tailscale in place. It does not revoke device access.

Restore safe permissions and the original configuration at the deployed
revision. If a device was lost, revoke it first. If an update was interrupted,
follow [release recovery](../../docs/release-snapshots.md#recovery) first.
Otherwise disable selected Chat first with `./pi disable chat`, then
`./pi disable anime` if selected. Run `./pi disable media` only if you
stopped Media. [Re-enable](../../docs/access.md#return-a-disabled-app-to-service)
the modules you disabled in reverse order. Keep the existing keys, matching
images and data.
Check doctor, bookmarks, both logins and denied devices before use.

## Optional HDMI fallback

Skip the projector grant and step 5. If already paired, remove network
playback as described above.

Connect HDMI0 on the Pi to the projector. Select HDMI on the projector and
plug a keyboard into the Pi for the first run. On supported 64-bit Raspberry
Pi OS, install Kodi separately from the OS repository if needed.

```sh
sudo apt update
sudo apt install kodi
```

Use a separate **non-admin** local Linux account for playback, without Docker,
sudo or access to the project or its keys. On a new Pi, create it once with
`sudo adduser playback`. Set its own login password. Keep your admin SSH
session on the laptop. At the projector, log in as `playback` using the USB
keyboard and run `kodi`. Check that it can use the display, audio and input
devices. Do not replace the Pi OS installation with a
dedicated media OS. Test a local video, audio, pause, seek, resume, Japanese
audio and English [ASS subtitles](https://kodi.wiki/view/Settings/Player/Subtitles).
Try 1080p first. Test HEVC and 10-bit H.264 independently. This module does
not transcode video.

If the projector supports HDMI-CEC, use [Kodi's CEC settings](https://kodi.wiki/view/CEC)
to ignore display standby and
disable waking the projector on startup. Check the remote's arrows, OK, back
and play/pause. If key forwarding fails, pair a Bluetooth remote to the Pi.
Verify that switching the projector off leaves SSH, DNS and Tailscale running.

In Kodi on the **Pi**, add a network location with **WebDAV server (HTTP)**,
`127.0.0.1`, port `8091`, path `dav/` and the `player` credentials. Name it
**Home Pi**. Change an existing source to 8091 before use. Exit Kodi and sign out of
the local account before leaving the room.
