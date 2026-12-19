# Remaining work

The [phone setup and playback work (#16)](https://github.com/ash0ts/home-pi/pull/16)
and [owner Library, offline reading and Chat (#17)](https://github.com/ash0ts/home-pi/pull/17)
are merged. For [phone kit v3](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v3)
use the [fresh setup](phone-setup.md) or the [existing installation procedure](updates.md#from-a-phone-kit).
See [delivery evidence](implementation-status.md)
for the difference between a kit snapshot, source commit and later checkout changes.

**Before deployment**, use a clean reviewed revision for the [updater](updates.md). Start
the [live checklist](#ordered-checklist) with inventory. Use [first boot](setup.md#if-your-pi-is-not-set-up-yet)
for blank media only. Keep real device details in ignored `local/`.

## Security follow-up

- [x] Check managed routes across listeners, verify live credential mounts, restrict queue writes and document owner and player password changes.
- [x] Guard retained data and interrupted updates, require reviewed snapshot IDs for retention and hold conflicting releases and future episodes.
- [x] Gate browser startup on VPN health after restarts and limit monitoring container privileges.
- [ ] Recheck [upstream packages](image-review.md) before use. Verify device grants, LAN isolation, cold boot, tunnel loss, DNS under playback load and a quarantined restore on the actual hardware.

## Connected household

Repository changes below are separate from the original merged baseline.
No deployment, account changes, pairing or notification delivery are implied.

- [x] Add offline module browsing, concise diagnostics, version checks, route auditing and full-backup coverage.
- [x] Prepare [role examples](access.md#who-can-open-what), [household templates](household.md), [lost-device recovery](recovery.md#when-a-phone-or-the-pi-is-lost) and [opt-in monitoring](monitoring.md).
- [x] Add an [illustrated household guide](guide/README.md) with an offline reader, technical notes, editable drawings and a print edition.
- [x] Require complete routine captures, check storage before pauses, track the exact interrupted writer and test separate full, scoped and rollback retention with disposable encrypted repositories.
- [x] Protect existing keys, imported selections and retained app state. Check local Docker targeting, core mounts and listeners, and reverse verified route changes on failure.
- [x] Separate [scheduled checks](monitoring.md) from owner review. Prepare an opt-in [backup timer](operations.md#schedule-only-after-a-recovery-drill) without automatic DNS interruption permission.
- [x] Give the standard [Home page](household.md#put-everyday-actions-first) a help card, preserve the current drawing during keyboard navigation and check offline sources and exports in CI configuration.
- [ ] Verify private bookmarks and permissions on a phone and laptop, check direct links from a denied client and test the printed card on isolated guest Wi-Fi.
- [ ] Open the help sheet and one appliance manual offline. Check the reminder and a second trusted sign-in path without the primary phone.
- [ ] Observe a scheduled full backup, successful application restore, monitored failure and recovery, and independent check-in expiry. Use the ordered live checklist for prerequisites and evidence.

## Useful-home extensions

The owner selected these extensions on 2026-10-05. Repository delivery and live
acceptance are separate; do not mark either complete using evidence from the other.

- [x] Prepare [network setup](network.md): device names, conservative Pi-hole profiles, guest boundaries, remote DNS and native monitoring. Remote DNS defaults off and requires explicit boundary review before a scoped Pi-hole change.
- [x] Deliver an optional [Home Assistant Container module](../modules/home/README.md) with loopback/private access, stop-consistent state and isolated networking. No hardware or integrations are selected automatically.
- [x] Deliver an optional [Syncthing module](../modules/files/README.md) with private admin access, explicit pairing, full stop-consistent state and independent recovery instructions. No incoming sync ports or folder choices are published automatically.
- [ ] Verify network setup on one personal client, then expand only after DNS continuity and guest/IPv6 checks pass.
- [ ] Verify remote DNS from allowed/denied off-LAN clients and test loss/recovery of home connectivity.
- [ ] Enroll Kuma monitors and optional speed history; test phone notifications and an off-Pi observer if full outage alerts are wanted.
- [ ] Select one real automation device; verify useful behavior, reconnect, state restoration and DNS capacity with Home Assistant enabled.
- [ ] Select one personal computer/folder; verify sync, conflict/deletion behavior, independent file recovery and DNS capacity.

Record deployment status, device choices and recovery details privately.
The live checks above require verification on the intended hardware.

## Personal media

- [x] Add [phone setup](phone-setup.md), earlier-installation checks and
  separate spare preparation. Test device changes and private login boundaries.
- [x] Separate phone setup, Mac setup and [existing kit updates](updates.md#from-a-phone-kit).
  Check interrupted phone setup, Library search after a comic import and
  guest Wi-Fi names with spaces in isolated fixtures.
- [ ] Test recovery of an earlier installation, including existing accounts
  and a restore from an independent backup.
  Verify Imager, the phone’s SSH forwards and denied admin routes on a spare.
- [x] Prepare the [one-owner setup](personal-setup.md), private bookmarks and
  optional [media module](../modules/media/README.md) with separate owner and
  playback logins. The repository leaves the projector and network unchanged.
- [x] Add headless setup, device-specific grants and a separate [Kodi playback
  endpoint](../modules/media/README.md#5-connect-kodi-over-wi-fi) for Android TV.
- [x] Add opt-in [Anime](../modules/anime/README.md) with owner-only discovery,
  local follows, optional sub estimates, manual matching rules and per-release approval.
- [x] Separate Anime, the queue and playback on private ports 8455, 8453 and
  8454. Preserve pending approvals, verify runtime files and pause both writers
  for a joint backup. See [release recovery](release-snapshots.md).
- [x] Expand the private [Library](../modules/anime/README.md) to movies and TV
  with optional charts, a watchlist and owner-supplied magnet matching. Existing
  `anime` installations keep the same identity, paths and private route.
- [x] Add opt-in movie and TV release checks to Library. Match recent lists
  locally and require owner approval for each queue entry.
- [x] Align setup previews and private bookmarks. Test title-specific review,
  interrupted sends and Kodi folder instructions in [two browsers](implementation-status.md#setup-and-daily-use).
- [x] Add the [Mac launcher and guided setup](personal-setup.md#guided-setup-from-your-mac).
  Check transfer, approvals, resume and role separation in disposable fixtures.
- [x] Add [Watch, Read and Home](../modules/anime/README.md#one-bookmark)
  to Library, separate private lists and optional phone app enrollment.
  Exercise the three tabs, feed and calendar exports and queue checks in fixtures.
- [x] Add owner comic imports, synced page and scroll positions, flight PDF
  export, manual return from offline reading and on-demand chapter lists.
  Gate [private text chat](../modules/chat/README.md) behind a separate
  model download and activation. Verify the phone guide and socket boundaries in fixtures.
- [ ] Try a licensed comic on two actual devices, open the PDF in airplane
  mode, restore the book and verify the player and denied clients cannot
  open it. If Chat is selected, check ARM64 inference, memory, temperature,
  playback and DNS under load, reboot, denied devices and recovery.
- [ ] On hardware check the phone bookmark, separate logins, saved chapter,
  household record, actual feed import and calendar date after a restore.
  Test both opt-in app forwards and check that the projector remains denied.
- [ ] On a new Pi, verify the SSH fingerprint, package source, login, temporary
  tunnels and resume after the first sign-in. Keep the independent LAN login.
- [ ] Check both charts and both release feeds through the Pi VPN. Confirm
  stale matches pause during an outage. Check a film and two TV seasons with
  permitted releases, Kodi categories, watch history and off-device restore.
- [ ] Recheck [upstream image fixes](image-review.md), run the exact replacement
  containers on the Pi and verify all three login boundaries before sharing access.
- [ ] Verify the actual feeds and optional token, compare one known episode
  and a delayed or split season, then check denied devices, tunnel loss,
  Kodi audio and dialogue subs, scoped disable and a private restore.
- [ ] After core recovery, verify app availability, pairing, private logins
  and denied devices. Verify VPN startup, loss and recovery with peer and DNS
  evidence, then test Wi-Fi playback, capacity, backup, restore and scoped disable.
  Record actual results only in ignored `local/`.

## Ordered checklist

Pilot the standard selection with household DNS unchanged. Try filtering on
one personal device while another stays on its usual resolver. Verify fallback
and return before expanding. Once recovery and monitoring work, try one
[appliance record and reminder](household/handbook.md), a guest walkthrough
and one lamp with a physical switch. Keep [research feeds](../modules/reading/README.md),
privileged tools and other experiments optional. Retain an experiment only
if its recurring use justifies the measured load and maintenance.

Check a box only when its completion evidence exists. Record a short redacted result, UTC date and private evidence location beneath the item; leave unavailable checks open. Optional work can be explicitly deferred without calling it verified.

- [ ] **1. Inventory the actual Pi and network.** Use [home security](home-security.md#start-with-a-private-inventory) and the [private inventory template](home-network.example.md). Establish hardware/OS, mounted storage, UID/GID, listeners, host VPN and tailnet state; inventory project/services/images/mounts if already installed. Complete owner router/account review and identify allowed test clients. **Done when:** dated inventory exists, a second management/recovery path works, and the DNS continuity policy is agreed. Read-only observation does not authorize configuration changes.
- [ ] **2. Establish recovery and prove restoration.** Follow [recovery](recovery.md). Choose a physically independent encrypted destination and separately recoverable credentials before startup. For a fresh Pi, start core in step 3, then return here to back up and restore its application state before changing household DNS or adding extras. For an existing deployment, complete the drill before migration. **Done when:** restored application data is usable and the recovery procedure is recorded. Never start a duplicate restored DNS/Tailscale identity alongside the original. The local restic fixture does not satisfy this step.
- [ ] **3. Start core or migrate an existing deployment.** With live authorization, a fresh Pi follows [new-install setup](setup.md#new-installations) after inventory and recovery preparation. An existing deployment completes the step 2 drill, then follows [reviewed updates](updates.md), preserving project/mount/key/Tailscale identities and retiring Watchtower only if observed. Change one service or coupled module at a time. **Done when:** the intended revision/images are running, scoped doctor passes, data is preserved and independent management works. Legacy Webtop needs the explicit [pair cutover](browser-vpn.md#maintenance); initial enablement does not migrate an already selected app.
- [ ] **4. Verify clients and network boundaries.** Complete the [access matrix](home-security.md#access-acceptance-matrix), private HTTPS/application login, normal-client DNS coverage, and a planned DNS outage/return drill. **Done when:** allowed and denied clients behave as intended for direct/proxy paths and both applicable address families. Missing IPv6 test access remains unverified. Preserve employer/device DNS policies and record exceptions.
- [ ] **5. Set up native operations.** Follow [operations](operations.md): maintain Homer links, enroll Kuma monitors and an authenticated notification destination, and schedule backups after validating the command/window. **Done when:** an actual scheduled off-device backup completes, age/coverage and disk checks have an owner, and authorized failure/recovery notifications arrive on the phone. Automatic stale-backup/disk alerts and full-Pi outage detection remain gaps until an existing integration/off-Pi observer is selected and tested; do not build a custom alert engine by default.
- [ ] **6. Accept only the optional apps the owner wants.** Use each selected module's acceptance: [reading](../modules/reading/README.md) for feeds/read state, [browser](browser-vpn.md) for streaming and the IPv4/IPv6/DNS fault matrix, [home](../modules/home/README.md#live-acceptance) for a real device/automation, and [files](../modules/files/README.md#live-acceptance) for selected-folder sync and recovery. **Done when:** private enrollment, useful behavior, retention, restore and workload checks pass for each selected app, with core DNS/Tailscale unaffected. Unselected apps stay disabled; a healthy VPN container is not privacy evidence.
- [ ] **7. Observe normal operation.** Follow the [capacity and maintenance procedure](operations.md#retention-and-capacity). Measure actual Pi DNS latency, RAM/swap, disk and thermal behavior at idle and under each optional workload; review retention and supported OS/router maintenance. Perform an authorized reboot and 24-hour observation. **Done when:** measurements, reboot recovery and any remaining limits are documented. Add resource caps only when measurements justify them.

## Waiting for hardware and choices

- Live file sync: the optional module is merged; pairing and acceptance wait for specific personal folders/devices and independent backups.
- Live home automation: the optional module is merged; pairing and acceptance wait for an actual device/integration and hardware choice.
- Custom portal generation, alert engines and measurement frameworks: use native tools and short runbooks unless a demonstrated requirement changes that decision.

## Resume here

Use the repository [home-pi skill](../.agents/skills/home-pi/SKILL.md). A new session can start with:

> Read AGENTS.md, the home-pi skill and docs/TODO.md. Verify the current branch/PR and delivery evidence, then continue the first unchecked item whose inputs and authorization are available. Keep the change small and use existing tools/runbooks. Do not repeat completed implementation or turn repository work into live deployment. Update the checklist with observed evidence and leave a concrete next action.

**Next hardware step.** [Check the original before booting or writing](phone-setup.md#check-first).
If the Pi is off, keep the original card aside and use only the spare. If
already running, verify the host before inventory. The installed version,
accounts, network policy and recovery status remain unknown.
