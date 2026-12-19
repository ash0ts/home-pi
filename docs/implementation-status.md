# Delivery and validation

Continue from the [remaining-work checklist](TODO.md). Keep evidence from a
checkout separate from tests on the actual household network.

## Public kit and current checkout

The [v3 release notes](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v3)
list the checksum, source commit and installed snapshot ID. Keep all three
with the matching kit for recovery. Existing installations use the
[reviewed update procedure](updates.md#from-a-phone-kit).

**Changes in v3** include refusing an unverified Git status, rechecking
Home before enabling phone apps after an image pull, and keeping newly
imported comics visible when a search was active. A socket test covers the
initial burst of Library assets. The guest card preserves spaces in the
network name.

On 19 December 2026 the checkout passed 608 Python tests, five PDF export
tests and two Library browser runs (Chromium and WebKit). The guest card
also passed an offline check in both engines with synthetic names and
passwords. Static validation used dummy Compose settings and the existing
ARM64 image records. All 12 illustrated chapters matched their HTML and
PDF exports. The Pi, projector and home network still need the
[device checks](TODO.md#ordered-checklist).

### Earlier kit verification

The [v2 release](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v2)
uses the source at [`6faf48b`](https://github.com/ash0ts/home-pi/commit/6faf48b389bb0826d425b9ac3ae13100adff0d97).
Its download matched the published checksum. A disposable transfer of the
embedded Git bundle produced snapshot `944a3c5ed0b8df53bbae3881b38096090faaa46b`.
The snapshot and source commit have the same Git tree. The kit omits the
source history and points its remote at a local bundle. Keep the installed
snapshot ID when following [phone kit updates](updates.md#from-a-phone-kit).

## Personal media

### Setup and daily use

The [phone kit](phone-setup.md) checks standard paths on a running Pi or
the original card in a separate reader. Device and Imager tests use
synthetic drive metadata, temporary private files and fake commands.
Transfer tests use a real disposable Git bundle. Phone access tests keep
both admin pages unpublished. No real card, account, network access,
first boot, Imager write or hardware restore is established by these tests.

The [Mac launcher](personal-setup.md#guided-setup-from-your-mac) transfers a
matching Git bundle and opens a guided session. Tests use a disposable Git
checkout and simulated SSH, package installation, Docker, Tailscale and DNS.
They cover pausing before Media, resuming through Library, reopening a
completed setup and refusing changed plans or incomplete deployments.

Both login roles were also checked against isolated Media and Library
gateways using synthetic credentials and simulated VPN health. Hardware
startup, actual sign-in, the device policy, tunnel failure and recovery on
the household network still require owner verification.

Module previews show the affected services and dependencies. Invalid access
options stop before reading private settings or contacting Docker. The
bookmark and diagnostic commands use the same three local listener checks.
These checks cannot establish which devices your network lets through.

The [phone workflow](phone-setup.md#add-playback-and-library) starts in Library. Review matches
under a saved title to limit results to that title. A confirmed send shows
the Kodi folder. If the reply is lost, Library reads back the result without
repeating the add. A pending send can be checked in History. Saving minutes
keeps the watched flag and leaves the release feeds alone.

For the optional browser check, run `python3 -B tests/library_browser.py`
on a development machine with Node, Playwright for Node and its Chromium
and WebKit browsers available. The test uses a temporary Unix socket and
synthetic releases. Both widths passed locally, including a film and a
series with the same name, a lost reply and a pending anime send. The test
checks three explicit approvals against three queue calls. CI checks the
JavaScript syntax. Neither the Pi nor the default test suite needs Playwright.

### Owner Library

The optional browser check also saves and searches notes, tracks a chapter,
checks two shopping entries, validates selected OPML and calendar downloads,
and checks an existing send without replaying it. It uses a stub for browser
AI and covers the unavailable path. No real model or calendar is required.
Unix socket fixtures cover private files, stale revisions, malformed edits
and interrupted writes. Phone guide tests use fake forwards, confirmations
and network inspection. None establishes phone login, model availability,
publisher access, device isolation or a working automation in the home.

The browser check also imports an image comic, reopens the same saved
page and vertical position, downloads a three-page PDF and records an
offline page. It uses a synthetic WEBTOON response and a stub for
private Chat. WebKit's request interceptor omits Blob bodies, so the test
passes the original synthetic Blob bytes to the same Unix socket handler.
`node --test tests/travel.cjs` checks PDF structure and limits. Other
fixtures check the model download and checksum, stale socket, request
bounds, owner nonce and mount policy. The model and runtime image have
not been installed on the Pi. Browser fixtures bypass the deployed proxy,
Tailscale and actual device file storage.

### Security review follow-up

On 19 December, a replay of the 13 original defensive checks passed with
synthetic state. Managed access checks now cover alternate listeners and
extra bindings. Recovery retains evidence for interrupted service groups,
blocks ambiguous first starts and requires an exact retention review.
Library holds cross-category conflicts and known future episodes.

In a network-isolated ARM64 fixture the pinned gateways accepted only the
intended owner and player logins. The queue denied missing and cross-site
write metadata. Both gateways reported stale binds after replacing dummy
password files. After recreation both accepted the replacements and rejected
the originals. The VPN health endpoint was simulated. A separate isolated
monitoring fixture passed its health check and loopback ping. A disposable
encrypted restic repository preserved full, scoped and legacy snapshots
while deleting the exact reviewed test ID.

The [image review](image-review.md) records remaining upstream advisories.
Real tailnet permissions, VPN failure containment, DNS reliability under
load, Kodi playback and recovery from an independent backup remain unverified.

### Automatic movie and TV releases

On 19 December the [Library](../modules/anime/README.md#movies-and-tv-shows)
gained an optional switch for recent YTS movie and showRSS episode checks.
The Pi matches saved titles in memory. Only an owner approval sends a hash
to the existing queue. The switch starts off, including for existing owners.

All 393 local tests passed with restic 0.20.0. They cover opt-in, fixed
requests, malformed metadata, conflicting identities, stale matches,
VPN failure, same-origin approval and recovery after an uncertain send.
Static checks passed with dummy Compose models and 16 pinned images.
Chromium at 390 and 1160 pixels and WebKit at 360 pixels exercised both
automatic and manual matching with fictional releases and a simulated queue.

Separate HTTPS checks from the Mac parsed recent metadata from both sources.
No peers or trackers were contacted. Availability through the Pi VPN, tunnel
failure behavior, owner isolation, Kodi playback and recovery on the target
hardware still need live checks.

### Movie and TV expansion

The [Library](../modules/anime/README.md) update keeps the existing owner
address, playback address, `anime` module and joint backup. On 19 December
the local suite passed 369 tests with restic 0.20.0, including synthetic
chart failures, collisions, opt-out during refresh, atomic imports, season
numbering, approval checks and pending sends across restarts. Static
validation passed with dummy Compose models and the 16 existing image pins.

Chromium at 390 and 1160 pixels and WebKit at 360 pixels exercised movie
and TV saving, batch review, progress, anime approval and chart opt-out
using the actual phone UI, temporary owner state and simulated providers
and queue. Public chart samples confirmed the metadata shape. Real chart
availability through the Pi tunnel, playback, device isolation and recovery
on the household equipment remain unchecked.

### Security fixes for the 19 December review

For a new device use the [one-owner checklist](personal-setup.md). For a
running Media installation, follow [migration and recovery](release-snapshots.md)
before changing commits. Use the **Library** bookmark on **8455**. The old
queue path no longer opens the library.

- An isolated ARM64 fixture tested all six services with simulated VPN
  health, a private loopback listener, a dummy owner and a dummy player.
  The player could list the empty folder on playback only. Both owner
  addresses rejected the player. The queue listener returned 404 for
  WebDAV for every role. A separate receiver confirmed that credentials,
  cookies, forwarded client addresses and Tailscale identity headers were
  absent from all three upstream requests.
- The same fixture verified the socket handoff, app protocol, backup
  inventory, and unchanged served JavaScript after a checkout edit and
  writer restart. Tests covered an interrupted approval, failed backup
  upload, a failed post-update readiness check and paired writer recovery.
  Chromium and WebKit exercised the phone workflow with fictional data.
- The [image review](image-review.md) covers 16 distinct ARM64 images.
  The reviewed manifests and saved per-image scan results matched the
  lock. Docker Hub rate-limited the subsequent live registry check and
  replacement downloads. The runtime fixtures used cached Python 3.13
  and nginx 1.30.9 builds from the previous pins with the current
  TorrServer digest. Run the exact replacements and [live checks](TODO.md#personal-media)
  before relying on this setup. No household devices or policies changed.

### Earlier test results

The [Anime extension](../modules/anime/README.md) to `dc91833` passed 295
local tests with no skips on 2026-12-18, including 41 Anime tests. Static
validation, guide consistency and registry inspection of all 16 ARM64
image references passed. Chromium and WebKit exercised discovery, follows,
matching, history, errors and recovery using fictional feeds and a simulated
queue, with layouts checked at 320, 390 and 1280 pixels.

An isolated ARM64 Compose project used the pinned Python, gateway and
TorrServer images with external networking disabled and simulated tunnel
health. It verified owner access, player and anonymous denial, rejection
of an unconfirmed POST, listing an empty queue, and continued queue and
WebDAV access with Anime stopped. The [live checklist](TODO.md#personal-media)
still covers the real providers, VPN, permissions, playback and recovery.

The Wi-Fi extension to `b106e39` passed 254 local tests with no skips,
static validation and guide consistency checks. Tests cover separate
device grants, ambiguous or swapped ports, playback enrollment and
removing the projector while preserving the queue. The isolated ARM64
fixture also tested the second gateway listener with external networking
disabled. The player could list an empty folder. Anonymous requests, writes
and access to queue functions were blocked, including requests with the
owner port in the Host header. Real Tailscale policy, Wi-Fi, Kodi playback
and VPN failure behavior still need [live checks](TODO.md#personal-media).

Local verification on 2026-12-18 covered the [optional module](../modules/media/README.md)
and [one-owner setup](personal-setup.md) based on `4c6bd69`. The full suite
passed 249 tests with no skips, including temporary encrypted recovery.
Static validation passed and registry checks confirmed 15 distinct ARM64
image references.

A disposable ARM64 Compose fixture ran the pinned gateway and TorrServer
on loopback with external networking disabled and simulated VPN health.
It checked startup, owner login, denial of anonymous and wrong-role requests,
read-only listing of an empty WebDAV folder, rejection of writes and playlists,
and restart. No live VPN, peer traffic, playback, Tailscale permissions,
projector or household network was tested. See the [live checklist](TODO.md#personal-media).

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
