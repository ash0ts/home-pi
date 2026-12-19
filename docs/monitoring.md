# Know when the Pi stops checking in

![At 08:16 in this example, the last check-in was at 08:00. The external receiver's 15-minute wait has expired.](guide/art/watch-2.svg)

These optional examples use two separate Uptime Kuma **Push** monitors. No
unit, monitor or notification is installed by setup. Choose a receiver and
authorize test messages before sending anything.

| Monitor | Sender on the Pi | Receiver and suggested heartbeat interval |
| --- | --- | --- |
| Pi check-in | [Heartbeat service](monitoring/home-pi-heartbeat.service) every [5 minutes](monitoring/home-pi-heartbeat.timer), independent of Docker | Existing Kuma **outside** the home's power and internet connection, 900 seconds |
| Operational checks | [Checks service](monitoring/home-pi-checks.service) every [30 minutes](monitoring/home-pi-checks.timer), only after automatic checks pass | Existing private Kuma on the Pi or the independent receiver, 5,400 seconds |

With [phone setup](phone-setup.md#set-up-the-spare-from-the-phone), keep
Kuma's admin route closed. A temporary phone SSH forward ends when you
disconnect. Use an existing reachable HTTPS receiver or keep the
[manual routine](operations.md#a-maintenance-routine) until one is available.
For fewer alerts, notify only on missed intervals and recovery.

In [Kuma's editor](https://github.com/louislam/uptime-kuma/blob/2.5.13/src/pages/EditMonitor.vue)
start with zero retries. The intervals already allow missed runs. A
[missing heartbeat](https://github.com/louislam/uptime-kuma/blob/2.5.13/server/model/monitor.js)
means the receiver has stopped hearing from the Pi. Power, connectivity, a
failed timer or receiver access could be responsible. The external receiver
also needs [phone delivery](operations.md#register-native-monitors-and-notifications)
independent of home. Without one, leave full outage detection unverified.

## Prepare privately

- Use a different direct, trusted HTTPS Push URL for each monitor. Confirm
  the Pi can reach the receiver without opening any inbound ports. Disable or
  redact request-path logging at the receiver and any proxies first. Anyone
  with the URL can [submit a heartbeat](https://github.com/louislam/uptime-kuma/blob/2.5.13/server/routers/api-router.js).
- Using a private editor, save each URL as the only line of its own
  [curl config](https://curl.se/docs/manpage.html#-K), in the form
  `url = "REPLACE_WITH_PRIVATE_HTTPS_PUSH_URL"`. Use atomic writes to regular
  root-owned mode 0600 files in a private directory, `/etc/home-pi/heartbeat.curl`
  and `/etc/home-pi/checks.curl`. The units use [systemd credentials](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html#Credentials);
  `heartbeat.service` discards all output, while `checks.service` logs only the
  redacted `./pi doctor --operations --summary` pre-check to `journalctl -u home-pi-checks.service`
  with `curl` kept completely silent. Keep URLs out of shell arguments, logs, Git,
  unit files and notification text. Keep TLS verification enabled.
- Leave extra disk headroom above 20% for temporary `local/backup-stage`
  archives during long off-device uploads. A numbered `disk.*` check can
  refer to any inspected state path.
- For checks, replace `CHECKOUT_OWNER` and the absolute checkout path in a
  private unit copy. Use the normal non-root owner and their existing Docker
  access. If already configured for noninteractive Docker sudo, set
  `Environment=PI_DOCKER_SUDO=1` in that service only. Never source `.env`.

## Prove the alert path first

1. Start with a **disposable** Push monitor and a separately named copy of the
   heartbeat service pointing to its own test credential. Use a short test
   interval. Verify and load the test copy as below, without a timer. After
   authorization, use `systemctl start` on that service, confirm receipt in
   Kuma, let the interval expire, then start it again. Verify both failure and
   recovery on the phone. Repeat for each receiver. This works before household
   reviews are complete.
2. To test suppression, use a disposable copy of the checks service with the
   test credential. Substitute `/usr/bin/false` for the pre-check and confirm
   no push arrives, then `/usr/bin/true` to verify recovery. Reload units after
   each edit. Use the isolated [backup](../tests/test_recovery.py) and
   [disk](../tests/test_doctor.py) fixtures for threshold tests. Never fill
   a disk, edit a live marker or interrupt DNS for a drill. Remove test copies
   and retire test credentials. Keep incomplete reviews pending.
3. Run `./pi doctor --operations --summary` as the checkout owner. The original
   [pre-check](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html#ExecStartPre=)
   withholds the push on failed or unverified automatic checks. Examples include
   missing or incomplete full backups, age over 36 hours, unexpected storage,
   a pending writer recovery, state disks below 20% free and route drift.
   A planned backup can skip a check-in while a writer is paused. Confirm
   the next check succeeds. Keep checking backups and disk manually until
   this passes. Verify [restoration](recovery.md) separately.

Run `./pi doctor --home-baseline --summary` every four weeks and after relevant
changes. Keep [owner evidence](diagnostics.md#private-manual-observations)
current. An overdue account review stays visible there while backup and disk
alerts continue to work. **Library source failures are advisory**. A check-in
can still arrive while a feed is stale. Review [Sources](diagnostics.md#media-library-and-chat)
when a release is missing. Check client permissions separately.

## Enable only the chosen timers

The external heartbeat can run while reviews are pending. Enable the checks
timer only after the automatic checks succeed. Install each reviewed
service and matching
[timer](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)
in `/etc/systemd/system/`. Verify both with `systemd-analyze verify`, reload
units with `systemctl daemon-reload`, then use `systemctl enable --now` on the
timer only. Verify two scheduled receipts and the next run in
`systemctl list-timers`. Record dated results privately in `local/`. To retire
a monitor, disable and stop its timer, pause its monitor and revoke the Push URL.
Schedule [full backups](operations.md#backups-and-freshness) separately. Neither
monitor performs maintenance or restarts anything.
