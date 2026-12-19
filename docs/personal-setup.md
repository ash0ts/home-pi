# Home Pi for one person

**Using a personal phone and a spare drive?** Start with the
[original-card check and phone setup](phone-setup.md). This path needs
no laptop and leaves both admin routes unpublished.

**This page covers a trusted personal Mac plus a phone.** The Mac handles
administration. Once Media and Library are ready, choose a release on your
phone, then use the projector remote. The Pi stays by the router.

| What you want to do | Where to go |
| --- | --- |
| Find a title or review a match | **Library** on the phone, ending in `:8455/` |
| Check a torrent or add a link directly | **Media queue** on the phone, ending in `:8453/` |
| Play or resume a file | **Kodi → Favourites → Home Pi** on the projector, port **8454** |
| Find household apps or offline help | **Home** on the phone |

Keep the two owner bookmarks separate from the shared Home page. On the Pi,
`./pi access bookmarks` lists the enrolled addresses and Kodi fields.
If a bookmark is missing, check `./pi doctor --summary` before changing anything.

## 1. Connect the Pi

**First, check the projector.** Connect your Android TV projector
to your home Wi-Fi, preferably 5 GHz with a strong signal. Find **Kodi**
and **Tailscale** in Google Play. Install both if available. Wait to pair
Tailscale until step 4. You can set up the Pi from your Mac without a
monitor, HDMI cable or keyboard.

- [ ] **Already running?** Skip imaging and first startup. Use the
  [existing installation guide](setup.md#existing-installations) and confirm
  the installed revision before adding media.
- [ ] **Blank drive only.** On the laptop, use [Raspberry Pi Imager](https://www.raspberrypi.com/documentation/computers/getting-started.html)
  to write Raspberry Pi OS Lite 64-bit. Choose your own login and hostname,
  enable SSH with your key and save the login in your password manager.
- [ ] Set the Pi by the router. With the power off, fit cooling and boot media.
  Connect Ethernet to the router and plug in the Pi 5 USB-C power supply.
- [ ] Find the Pi's Ethernet IPv4 address in the router's device list. Leave
  router DNS, VPN and port forwarding unchanged. Arrange an [off-Pi backup](recovery.md)
  and a second way to reach the Pi before startup.

### Guided setup from your Mac

**Have a public GitHub checkout?** [Start on the Pi](#2-start-home-pi-once).
The Finder launcher requires a clean `codex/media` checkout with its matching
private `local/home-pi-media.bundle`. GitHub source archives omit that bundle.

With both in place, double-click **Set up Home Pi.command** in Finder.
The Mac needs Python 3.9+, Git, OpenSSH and the private key matching Imager
in a default SSH location or loaded in the SSH agent. The launcher ignores
SSH aliases.

1. **Connect.** Enter your Pi username and private IPv4 address. Verify the
   SSH fingerprint. Approve the code transfer to `~/home-pi`, any missing
   [packages](setup.md#requirements) and first startup separately. Save your
   new Pi-hole password in your password manager.
2. **Sign in.** Sign in to Tailscale on your Mac and phone with MFA. Enable
   MagicDNS and HTTPS. Create a [single-use Pi key](https://login.tailscale.com/admin/settings/keys) with
   **Reusable** and **Ephemeral** off. Only you can check those switches.
   Paste the key at the hidden prompt. Confirm the Pi name in Machines.
   The guide saves the name and discards the key. Prefer a browser login?
   Use [private sign-in](access.md#https-registration), then resume.
3. **Check access.** Keep Terminal open. Use the Mac links to create your
   Kuma account (port 13001) and test Pi-hole (18081). Apply and test the
   [device policy](#3-sign-in-on-your-own-devices) before approving private
   links. Check Home from your phone. Block a harmless name you control in
   Pi-hole. The guide tests DNS on the Pi before saving the probe settings.
4. **Choose extras.** After a [restore drill](recovery.md#prove-application-recovery-and-prepare-cutover),
   Media can check both passwords and show your [Kodi settings](../modules/media/README.md#5-connect-kodi-over-wi-fi).
   You supply a separate Mullvad device, pair the projector and test
   [VPN failure and playback](../modules/media/README.md#before-regular-use)
   before adding [Library](#5-open-your-library-on-the-phone).

**Pause with Return at any yes/no prompt.** Reopen the launcher with the
same build to check progress. The Mac links close when SSH ends. Skip the
manual commands below when using the guide. For a different revision, a
stopped service or a partial startup, [check the existing installation](setup.md#existing-installations)
before continuing. Never repeat first startup to fix a sign-in.

## 2. Start Home Pi once

Connect from the Mac with `ssh USER@PI`. Use the verified login and address
from [first boot](setup.md#if-your-pi-is-not-set-up-yet). Keep this LAN
connection available independently of Tailscale.

For a public checkout, follow [New installations](setup.md#new-installations)
**through the Git status check only**. Choose one way to finish.

- **Guided.** Run `./pi guide` in the Pi checkout. Open the
  [SSH tunnels](access.md#https-registration) from a second Mac terminal when
  asked. Follow the [sign-in prompts](#guided-setup-from-your-mac), including
  the policy review below. Resume with `./pi guide` from the same checkout.
- **Manual.** Continue with [dependencies and configuration](setup.md#new-installations)
  through `./pi start`. If the services started and enrollment is pending,
  continue below. Keep them running.

For an installation from a bundle, keep it for recovery. Its Git remote
points to that file. Follow [reviewed updates](updates.md) for later revisions.

## 3. Sign in on your own devices

**Using the guide?** Complete item 2 and the phone checks below. The prompt
in Terminal handles enrollment and publishing after you confirm the logins.

1. **Laptop and phone.** Install Tailscale and sign in with the same personal
   account with MFA. On the Pi, complete [Tailscale enrollment](access.md#https-registration).
   Open the one-time link privately, set the Pi's full `.ts.net` name in
   `TAILNET_HOSTNAME` and enable MagicDNS and tailnet HTTPS.
2. **Tailscale admin console.** Save your current policy privately. In the
   [single-owner example](../config/tailscale-personal-policy.example.json),
   replace the owner email and the Mac and phone addresses with their
   **Tailscale IPv4** addresses from Machines. Omit the projector alias,
   grant and tests until step 4. Replace `other-device` with a denied test
   client's Tailscale IP or omit its alias and tests. Never use sample
   addresses. Apply `tag:home-pi` only to this Pi. Preserve unrelated rules
   and recovery access. Before pairing the TV, resolve any broad default,
   user or group rules that grant more access. [Grants add together](https://tailscale.com/docs/reference/syntax/grants).
   Start with Home on 443 for both devices and 8443 and 8444 only for the
   Mac. Remove 8453 and 8455 from grants and move them from accept to deny
   until you add each app. Test the policy before publishing any links.
   Keep the projector and other devices denied on every owner and admin port.
3. **Laptop.** Use the [temporary SSH tunnel](access.md#https-registration)
   to create your **Uptime Kuma** admin login and check **Pi-hole** with its
   generated password from your private configuration. Keep passwords in
   your password manager. On the Pi, after successful sign-in, run the following.

```sh
./pi access enroll uptime-kuma
./pi access plan homer pihole uptime-kuma
./pi access apply homer pihole uptime-kuma
./pi access bookmarks
./pi doctor --summary
```

Open the **Home** link on the phone and use the browser's **Add to Home
Screen** action. Do the same for **Media queue** after step 4. Check **Home**
over cellular with Tailscale on. Confirm both admin pages are blocked on the
phone. With Tailscale off, a fresh private page should also fail to reach
**Home**. Verify a denied client too. Bookmarks show registered private routes.
Test the logins, then complete the [DNS probes](diagnostics.md#functional-dns-probes)
and [restore drill](recovery.md#prove-application-recovery-and-prepare-cutover)
before adding optional apps.

## 4. Add the projector

Follow [Watch over Wi-Fi](../modules/media/README.md) for the exact commands.
Prepare a separate Mullvad device and two passwords. Test both through SSH.\nAdd 8453 only to the owner grants and matching policy tests for the queue.
Pair the TV from your phone, grant that device only playback on port 8454
and enter the fields printed by `./pi access bookmarks` in Kodi.

| Where | What to use |
| --- | --- |
| **Phone → Home** | Your Tailscale account. No Homer password. |
| **Phone → Media queue** | Tailscale and the new `owner` password. |
| **Projector → Kodi → Home Pi** | Paired Tailscale device and the `player` password for read-only playback. |
| **Mac** | Admin bookmarks and SSH. Keep owner credentials off the projector. |

After testing the VPN, add one permitted release from the phone. Check
subtitles, seek and resume. When finished, exit Kodi and switch off the
projector. Confirm **Home** still opens on your phone. Leave the Pi powered on.

## 5. Open your library on the phone

Once manual playback works, [turn on Library](../modules/anime/README.md#turn-it-on)
on the Pi. Test the **owner** login from Media, add **8455** to the Mac and phone
grants and accept tests, and remove it from their deny tests. Keep the TV on
**8454** alone. Save **Library** on the phone. Its address is separate, so
the browser may ask for the same password again. The module ID remains
`anime`. A bookmark named **Anime** ending in `:8455/` still works. Replace
old `/anime/` links using `./pi access bookmarks`. Keep the existing Kodi favourite.

On a build with [Watch, Read and Home](../modules/anime/README.md#one-bookmark),
open **Watch → Discover**. The Home tab here is the owner's private list.
Keep the shared Homer page on 443 separate.

- **Anime** — Under **Discover → Anime**, follow a series for automatic
  episode suggestions. Optional sub estimates need an AnimeSchedule token.
- **Movies and TV** — Under **Discover**, choose **Movies** or **TV shows**.
  Save a title from the optional charts or enter its name and year. Use the
  premiere year for a series. Turn on **Watchlist → Automatic releases** once.
  The Pi checks recent movies every 10 minutes and episodes every 30 minutes
  while you have that kind of title saved. No new login is needed.
  If a title is missing, [add your own magnet](../modules/anime/README.md#movies-and-tv-shows).

Tap **Review matches** under one title or **Matches** for the full list.
Check the episode, year and file details. Tap **Send to queue** once for a
release you have permission to share. Refresh the same Kodi favourite and
look in `movie` for films or `tv` for anime and series. A file already in
the queue keeps its original folder.

**If the phone disconnects**, reconnect and refresh. Check **History → Check
queue** for a pending send. This looks up the previous choice without adding
it again. Use **Media queue** to check for an existing entry before retrying.
Kodi keeps its own resume point. The minutes in **History** are your notes.
