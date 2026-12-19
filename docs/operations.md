# Operating the Pi

These are owner-run procedures. Repository checks do not establish live Pi,
router, monitor, phone-delivery, or restore readiness. Complete the applicable
[home security checks](home-security.md) before expanding the live deployment.
No timer, monitor, notification destination, or household subscription is
installed automatically.

## A maintenance routine

![Example of two separate issues. Free space at 12% is below 20%. The last full backup at 41 hours exceeds the 36-hour limit.](guide/art/check-2.svg)

Vary the sample readings in **Technical notes** in the
[offline guide](guide/index.html#check). This only changes the example.

| When | What to check |
| --- | --- |
| After a change or alert | Run `./pi doctor --summary`, check the affected task on its usual device and confirm recovery. |
| Weekly | Confirm a complete scheduled backup reached the independent destination. Review storage growth and missed alerts. |
| Every four weeks | Run `./pi doctor --home-baseline --summary`. Recheck expiring accounts and device keys, retired devices, firmware, supported software and [reviewed updates](updates.md). Renew evidence only after actual checks. |
| Quarterly and before a migration | Restore a sample in isolation, check offline instructions and test the second management path. |

Use an existing calendar for these reminders. The weekly and quarterly
intervals are suggested defaults. Changes to network or account settings
require earlier checks. Manual evidence expires after 30 days.

## Keep Homer useful

Home on port 443 is the Homer dashboard. **Home inside Library** is the
owner's private list. Keep Library, Media queue and administration in
personal bookmarks. On the projector save only the Kodi playback source.

First startup seeds an empty `homer/assets` directory with `config.yml`,
`home-help.pdf` and `guide.html`. If you already have a configuration,
review your saved help files separately after an update. Setup leaves
them in place. Back up `homer/assets/config.yml` before
editing. Run `./pi access homer --yaml` for suggested household cards.
Compare them with `./pi access bookmarks` and test the links from an allowed
client. Add only the cards that work for everyone using this dashboard.
Remove links when a module is disabled. Never put tokens, passwords,
private document titles, or token-bearing query strings in dashboard links.
For a shared page, follow the [household layout](household.md#put-everyday-actions-first)
and keep administration in owner-only bookmarks. Check login and denied-client
behavior separately using [access](access.md).

## Register native monitors and notifications

Create or verify Uptime Kuma's admin login privately. With
[phone setup](phone-setup.md#set-up-the-spare-from-the-phone), reopen the
temporary SSH forward from phone loopback 13001 to Pi loopback 3001.
Sign out and close it when done. Keep admin ports 8443 and 8444 unpublished.
The [reviewed slim image](image-review.md) omits Chromium. If an existing
Real Browser monitor needs the bundled browser, resolve that dependency
before updating. The monitors below and [Push](monitoring.md) work without it.
In its UI, add the following monitors using actual reachable addresses:

| Monitor | Configuration and limitation |
| --- | --- |
| DNS | DNS type, Pi LAN or `health` bridge gateway address, port 53, permitted test domain, A record; verify host firewall allows the `health` bridge if UFW/nftables is strict. |
| DNS TCP reachability | TCP Port type, same resolver, port 53; a connected socket alone does not prove a valid DNS answer. |
| External or off-Pi HTTPS | HTTP(s) type from Kuma to a chosen internet target, or from an **off-Pi tailnet observer** to `https://ACTUAL_NODE.ts.net:PORT`. Kuma's isolated Docker bridge is not a tailnet peer and cannot reach Tailscale Serve listeners directly. |

Use `./pi doctor --json` for functional UDP/TCP and blocking-fixture checks after
configuration. A loopback address inside Kuma refers to that container, not the
Pi host. Check each observer's actual network path. Select sensible intervals and
retries, then use Kuma's built-in maintenance windows during planned work.
Monitor types follow the pinned release's [native editor](https://github.com/louislam/uptime-kuma/blob/2.5.13/src/pages/EditMonitor.vue).

Configure an existing authenticated ntfy destination through Kuma's notification
UI. Keep its token in private application settings, never in Git or dashboard
URLs. For self-hosted ntfy, set `auth-default-access: deny-all`, grant only the
required publisher/subscriber permissions, and verify anonymous publishing and
reading fail. See [ntfy authentication](https://docs.ntfy.sh/config/).
Self-hosted iOS instant notifications have an upstream push dependency; review
[ntfy's iOS delivery model](https://docs.ntfy.sh/config/#ios-instant-notifications).

When ready to send, explicitly test the destination in the UI and confirm receipt
on the phone in the background. Use a disposable endpoint to verify one failure
and one recovery notification. No notification is sent by repository setup.
An on-Pi Kuma instance cannot report its own full power/network failure; that
requires a tested observer outside the Pi's failure boundary. The
[optional timer examples](monitoring.md) separate reachability from failed
household checks. Configure the receiver to alert on a missed interval and
recovery, keeping successful check-ins silent.

## Backups and freshness

Follow [recovery](recovery.md) to prepare encrypted off-device storage and test
restoration. Use `./pi doctor --summary` to review the last full record. Missing,
invalid or incomplete coverage and a daily backup older than 36 hours need
attention. After enabling another service, arrange a new complete backup.
Confirm the recorded snapshot is still available at the independent destination.

### Schedule only after a recovery drill

1. Prove DNS fallback, independent management and an isolated application
   restore. Check staging space and how long each service pauses during a
   complete manual run. Leave the timer off if a pause would strand anyone.
2. Make private copies of the [backup service](monitoring/home-pi-backup.service)
   and [daily timer](monitoring/home-pi-backup.timer). Set the checkout owner,
   absolute working directory and agreed local time. Keep the job away from
   speed tests and updates. Keep `Persistent=false` to avoid a catch-up pause
   after boot. Check any required access to the backup repository from the
   service account, including SSH trust without an interactive login.
3. The example deliberately omits permission to pause running DNS. After
   approving that interruption, append `--allow-dns-interruption` to the private
   service's `ExecStart` line. Keep the full selection. Use
   `Environment=PI_DOCKER_SUDO=1` only for existing noninteractive sudo access.
   Never put repository credentials in a unit or source the checkout environment.
4. On the Pi, verify the two private copies with `systemd-analyze verify`.
   Install the reviewed pair in `/etc/systemd/system/` and reload systemd.
   In the agreed window, start only `home-pi-backup.service` once. Confirm
   service recovery, the full snapshot ID at the destination and a passing
   `./pi doctor --operations --summary` before enabling `home-pi-backup.timer`.
   Check the next scheduled run and its snapshot separately.

The example allows three hours for the run and seven minutes for a graceful
stop. [Mixed termination](https://www.freedesktop.org/software/systemd/man/latest/systemd.kill.html#KillMode=)
lets the main process handle cancellation. If a backup is interrupted, follow
[writer recovery](recovery.md#recover-an-interrupted-backup). Disable the timer
to retire the schedule and let any active job finish. Use the separate
[missed-check monitor](monitoring.md) to detect stale backups.

## Retention and capacity

Compose uses Docker's `local` log driver with `max-size: "10m"` and
`max-file: "3"`. This takes effect on recreation; verify Dozzle still works. See [Docker logging](https://docs.docker.com/engine/logging/configure/).
Speedtest preserves its six-hour schedule and 180-day retention; configure
`SPEEDTEST_SCHEDULE`, `SPEEDTEST_RETENTION_DAYS` and `SPEEDTEST_SERVERS` in private
`.env` after reviewing history needs and actual ISP/VPN egress. See its
[supported settings](https://docs.speedtest-tracker.dev/getting-started/environment-variables).
Review Pi-hole query retention in its UI before reducing retained history.
For Netdata, back up and edit its existing configuration instead of hiding it
with a replacement bind mount; use the [supported database limits](https://learn.netdata.cloud/docs/netdata-agent/configuration/database).
Check growth after a day and a week. Include backup staging and retained rollback
images in capacity planning; do not use `down -v` or broad pruning as maintenance.

On the actual Pi, record model/OS, image digests, UTC time and workload alongside
`docker stats --no-stream`, `free -h`, `vmstat 1 10`, `df -h`, and
`vcgencmd get_throttled` where available. For each actual data path, use
`findmnt -T /ACTUAL/DATA/PATH` to verify the expected disk is mounted.
Measure bounded UDP/TCP DNS queries from the same owned client to the declared
resolver, using a fixed permitted name and consistent cache conditions.

Check idle use first, then try one workload at a time. For Media and Library,
try a stream with subtitles, a book import and a full backup. With Chat
enabled, test a short reply. Include browser use, a speed test, a Home
Assistant workload or Syncthing indexing when selected.
Only combine loads after individual results pass. Record DNS failures/latency,
available RAM, swap activity, filesystem free space, temperature and throttling.
Proposed headroom is 25% available RAM and 20% free space on each data filesystem;
these are targets to validate, not measured guarantees. Protect DNS and remote
management first. On a 256 GB microSD, check free space again **during**
backup. Uncompressed archives share the checkout filesystem until upload
finishes. Retest DNS, playback and SSH together during a Chat reply before
relying on them. If Chat interferes, use `./pi disable chat` and verify
Library still opens.

Review supported OS/router firmware and security updates regularly. Raspberry
Pi OS uses its [supported APT maintenance procedure](https://www.raspberrypi.com/documentation/computers/os.html#manage-software-and-firmware-updates);
routine firmware maintenance does not require experimental `rpi-update`.
Before an authorized reboot, verify backup and alternate access; afterward test
mounted disks, DNS UDP/TCP/filtering, tailnet identity, private HTTPS, allowed and
denied clients, schedules, and recovery notifications. Keep timestamped evidence
privately. Live load baselines, a 24-hour observation, full-host outage detection,
phone delivery, and replacement-host recovery remain unverified until performed.
Browser VPN privacy remains a separate live gate. The optional
[home automation](../modules/home/README.md) and [file sync](../modules/files/README.md)
modules are delivered; actual device/folder choices, restoration and measured
workload acceptance remain pending. Maintain their native retention settings and
add dashboard links/monitors only after their private routes work.
