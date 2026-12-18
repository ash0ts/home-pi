# Remaining work

The original implementation and selected extensions merged through
[`8670510`](https://github.com/ash0ts/home-pi/commit/8670510):
[network setup (#10)](https://github.com/ash0ts/home-pi/pull/10),
[Home Assistant (#11)](https://github.com/ash0ts/home-pi/pull/11) and
[Syncthing (#12)](https://github.com/ash0ts/home-pi/pull/12), following the baseline
and [agent handoff (#9)](https://github.com/ash0ts/home-pi/pull/9).
The [documentation follow-up](https://github.com/ash0ts/home-pi/pull/14)
landed at `025316d`. The connected-household work builds on that revision.
See [delivery evidence](implementation-status.md) for checks and limits.

**Before deployment**, use a clean reviewed revision for the [updater](updates.md). Start
the [live checklist](#ordered-checklist) with inventory. Use [first boot](setup.md#if-your-pi-is-not-set-up-yet)
for blank media only. Keep real device details in ignored `local/`.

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

The owner confirmed on 2026-10-05 that the Pi is not set up yet. Hardware access,
automation devices and folder choices remain unknown. Native
settings and acceptance procedures are prepared; the live items remain unchecked.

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

Current handoff: the last owner hardware report was in October. Treat the
current deployment as unverified. Browse the catalog offline or use
`./pi doctor --summary` on a confirmed, configured host. No hardware access is
needed for the household templates or isolated repository work.
