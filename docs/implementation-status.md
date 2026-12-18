# Delivery and validation

Continue from the [remaining-work checklist](TODO.md). Keep evidence from a
checkout separate from tests on the actual household network.

## Connected household

### Local verification on 2026-12-18

These local checks cover the combined changes since
`025316d17ea67a3164e291c43bf9b1a00237b380`, including the earlier handoff.
Check CI for the exact PR revision separately. Household deployment remains
unverified.

- The full [test suite](../tests/run.sh) passed 214 tests with no skips in
  an isolated copy. Temporary restic repositories exercised encrypted
  recovery and a same-day full and partial retention preview. The preview
  performed no deletion. Missing services, wrong filesystems, cancellation,
  failed restart and interrupted route changes used fixtures.
- [Static validation](../scripts/validate.sh), ShellCheck, shell formatting,
  YAML lint, guide source and export consistency, skill metadata, relative
  file links and a redacted secret scan passed. A separate read-only registry
  check confirmed Linux ARM64 manifests for all 13 pinned images.
- Runtime commands now pin a local Docker socket. Import compares the
  installed and saved selections. Returning apps require verified retained
  containers, storage and pins when prior state exists. Initial clean startup
  and module enablement record deployment commits in `local/current-deployment.json`,
  `./pi recreate` reloads `.env` edits without changing pins, and `./pi update --reconcile`
  completes post-recreate readiness once transient probe issues are fixed.
  The [recovery procedure](recovery.md) records writer identity, backs up
  `local/home-evidence.json`, and distinguishes installed revisions from the
  checkout used to take the backup.
- Unified `./pi` owner workflows (`access`, `review`, `recreate`, `inventory`,
  `backup snapshots/forget`) and `scripts/check_images.py --write` eliminate
  manual mode-0600 JSON editing and Renovate lockfile drift. Host-networked
  Pi-hole disables built-in NTP listeners, Homer supports non-1000 `PUID:PGID`
  and seeds offline help assets on first start, Webtop caps `/dev/shm` at `1g`
  by default, and Speedtest/Home Assistant reverse-proxy configs match upstream.
- [Scheduled checks](monitoring.md) run independently of dated owner evidence
  and log redacted pre-check summaries to the systemd journal while keeping
  `curl` silent. Unit files were checked as examples only. The [backup timer](operations.md#schedule-only-after-a-recovery-drill)
  remains off and omits permission to interrupt DNS. A successful restart
  check cannot establish that DNS, remote login or a restored application works.
- The [guide](guide/README.md) retains 24 views and 12 printable tasks, with
  direct click-to-enlarge on illustrations and an offline client-side Wi-Fi QR
  generator in `docs/household/guest-card.html` verified with Chromium and
  Apple Vision barcode decoding.
  Offline Chromium and WebKit checks covered keyboard navigation, narrow
  screens, enlargement and operation without JavaScript. The [Homer card](household.md#put-everyday-actions-first)
  points to page 7 of a locally saved generic PDF. Installation and real
  device checks remain on the [live checklist](TODO.md#connected-household).

### Earlier handoff checks

The [illustrated guide](guide/README.md) covers 12 tasks in 24 editable
drawings. Browser checks measured text bounds and collisions for each drawing.
Offline Chromium and WebKit checks covered navigation, small screens, zoom,
keyboard use and sample readings. The print edition has one task per page.
The figures describe examples. They supply no device or network observations.

Local changes based on `025316d` add the offline catalog, startup and Engine
checks, a diagnostic summary, route auditing and full-backup tracking. The
[household guide](household.md) and [monitoring examples](monitoring.md)
use existing services. Nothing was installed or enabled on the Pi.

- All 169 tests passed locally with `./tests/run.sh`, including encrypted
  restic restores into temporary storage. Docker, Serve and household devices
  were simulated for runtime tests. `./scripts/validate.sh` passed with dummy
  Compose inputs. The household YAML, skill metadata and local links passed
  their checks.
- With dummy inputs, the offline guest card fit phone and desktop layouts and
  printed to a single PDF page. The policy examples were checked against
  declared routes. Timer settings and credential references were checked
  statically. No policy, timer or notification was applied.
- [Live acceptance](TODO.md#connected-household) still needs the actual router,
  clients and devices. Check guest isolation, outage recovery, the off-device
  repository, application restoration, systemd units and alert delivery there.

## Useful-home follow-up

The baseline merged on 2026-10-05 through
[`8670510`](https://github.com/ash0ts/home-pi/commit/8670510) includes
[network setup (#10)](https://github.com/ash0ts/home-pi/pull/10),
[Home Assistant (#11)](https://github.com/ash0ts/home-pi/pull/11), and
[Syncthing (#12)](https://github.com/ash0ts/home-pi/pull/12). Both new modules stay
disabled until selected. These changes do not deploy to the household.

The owner selected network setup, remote DNS, automation and selected-folder sync
on 2026-10-05. The [network guide](network.md) prepares native device profiles,
guest boundary checks and monitoring. Pi-hole retains local DNS by default;
remote DNS is opt-in with explicit boundary acknowledgment and scoped updates.
Tests check the gate and observed-vs-declared listener modes with fake commands.
No router/firewall/tailnet policy, notifications or client DNS settings were
changed. The actual hardware and recovery checks below remain pending.

The optional `home` module adds Home Assistant Container with an isolated bridge,
loopback backend, private enrollment/proxy instructions and full `/config` backup
classification. Its reviewed 2026.9.4 multi-platform manifest and ARM64 child were
read from the registry; runtime/device behavior remains a separate live gate.

A disposable ARM64 fixture on an internal Docker network ran the
Home Assistant HTTP probe and retained its configuration through recreation.
The fixture did not test host forwarding, owner login, real devices or restore;
its exact containers/network were removed.

The optional `files` module adds Syncthing 2.1.5 with a non-root process, private
GUI, no published incoming sync ports, disabled native upgrades and complete
stop-consistent identity/config/index/file state. Its multi-platform and ARM64
child manifests were verified from the registry.

A disposable internal ARM64 two-peer fixture verified native health, empty
initial folder selection, explicit pairing, direct file/edit sync, retained
identity after recreation, deletion propagation, and isolated identity/file
restoration from a stopped-writer copy. It contacted no household peers; its
containers/network were removed. This was not encrypted off-device recovery,
mobile support, guest isolation, conflict acceptance or a real Pi capacity test.

The complete local suite passed all 143 tests with no skips after using the
existing test-only restic binary for the encrypted recovery fixture. Static
validation, YAML lint and all 13 registry ARM64 checks passed. Live checklist
items remain pending.

### CI and merge record

The owner explicitly requested merging after local verification while the final
CI jobs were queued. GitHub merged all three PRs without a branch-rule bypass.
The [initial Syncthing revision's CI](https://github.com/ash0ts/home-pi/actions/runs/37363763773)
passed all 143 tests and static/registry checks. That result applies to its exact
head (`91f5dcc`), before the documentation evidence update; it is not a PASS for
every final PR head.

The [Home Assistant run](https://github.com/ash0ts/home-pi/actions/runs/37363758581)
later ended without executing steps because GitHub could not acquire a hosted
runner. This is an infrastructure failure, with no test result. Consult each
PR's checks and the [merged-revision run](https://github.com/ash0ts/home-pi/actions/runs/37364909056)
for current results. Do not infer successful CI or household acceptance from
merge status alone.

## Original baseline

Implemented from the supplied plan on 2026-10-05, starting at
`e7dd701654a4184ae31bb7ea527ac7a90d917ade`. The user requested a leaner stack:
seven dependent PRs, with native application configuration and manual operations
instead of custom portal, notification and measurement frameworks.

| Layer | Repository change |
| --- | --- |
| 1 | Deterministic private configuration, canonical Compose, inventory and home baseline runbooks |
| 2 | Current service settings and scoped, redacted readiness checks |
| 3 | Explicit service selection and owned private Tailscale HTTPS routes |
| 4 | Encrypted restic backups and fresh-target quarantine restore |
| 5 | Thin `pi` CLI and optional Compose modules with declared state/access |
| 6 | Immutable ARM64 images, backed-up scoped updates, CI and proposed dependency updates |
| 7 | Optional FreshRSS and browser VPN configuration, bounded logs and concise operating procedures |

E2's dashboard and notifications use Homer and Kuma's native configuration.
There is no generated portal, custom alert daemon, monitor database editor or
measurement command. At baseline delivery, E4 file sync and E5 home automation
were deferred. The follow-up above delivers the selected modules; actual pairing
and acceptance still require the owner's devices. Optional applications stay
disabled until selected; new installations select core plus Uptime Kuma.

### Baseline evidence

- Behavioral tests use temporary configuration and fake external commands; real
  Compose tests render dummy values and validate module ownership/state/access.
- Shell syntax, ShellCheck, shfmt, YAML lint and secret scanning are CI checks.
  `config/images.lock.json` records reviewed release tags, exact digests and
  ARM64 child manifests; CI rechecks runnable references against registries.
- Disposable ARM64 Docker checks verified Pi-hole DNS/listeners/effective
  upstreams, Homer startup, and FreshRSS SQLite/authentication/refresh.
- FreshRSS imported a local fixture feed and OPML. Real application read/star
  mutations and exported subscriptions survived recreation, stopped-writer
  archive capture, encrypted local restic backup/restore, and a separate
  restored application. SQLite integrity and numeric archive ownership passed.
  An extension marker survived. All uniquely owned fixture resources were removed.
- A disposable namespace fixture verified Compose waits for the owner and
  recreating both services attaches the consumer to the new owner. This was
  a namespace lifecycle check, not a VPN traffic test.

Local restic evidence does not establish off-device recovery. Mocked failed-update
checks do not establish a production migration or rollback. CI is the authoritative
record of commands/results for each exact PR head.

## Pending on the actual deployment

Pi/router inventory, original project/mount identity, account and client policy,
IPv4/IPv6 exposure, permitted/denied client tests, preserved Tailscale identity,
real off-device recovery, notifications and full-host outage observation remain
unverified. So do browser streaming/default-seccomp compatibility, VPN fault
behavior, actual Pi resource measurements and a 24-hour observation period.

Before cutover, complete [home security](home-security.md), establish independent
management and DNS continuity, retain previous images/configuration and a verified
backup, then apply and check one scope at a time. [Operations](operations.md),
[recovery](recovery.md), [updates](updates.md), and [browser VPN](browser-vpn.md)
describe the remaining work. Repository implementation did not deploy to the Pi
or change router, host firewall, VPN settings or notification destinations.
