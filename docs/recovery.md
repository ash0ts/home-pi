# Encrypted backup and quarantined recovery

## When a phone or the Pi is lost

![The lost phone and Pi appear separately. Identify only the missing phone on a second trusted device.](guide/art/lost-1.svg)

Keep a copy of these steps off the Pi. Before an emergency, confirm a second
trusted device can access the password manager, account recovery method,
router and backup provider with the Pi offline. Keep recovery codes separate
from the phone. Put contact details on the [offline help sheet](household/offline-help.md)
and keep credentials out of it.

**Lost phone.** Use the platform's lost-device controls from a trusted device.
For [iPhone](https://support.apple.com/en-us/120837), mark it lost and keep
it in Find My. Secure the identity provider, revoke affected sessions and
[remove that phone from Tailscale](https://tailscale.com/docs/features/access-control/device-management/how-to/remove).
Check device approval and re-enrollment. Review app sessions, paired devices
and notification destinations separately. A local copy of a document may
remain on the phone. Never remove the Pi's identity to revoke a client.
The phone's LAN SSH key works independently of Tailscale. From a trusted
console or a different verified session, confirm replacement access first.
Identify the missing phone's key by fingerprint and remove only that key
from the Pi user's [authorized keys](https://man.openbsd.org/sshd.8#AUTHORIZED_KEYS_FILE_FORMAT).
End its remaining sessions and forwards. Review cached owner logins and
any exported calendars and feed files. On the replacement, sign in as the
intended user and recheck both allowed and denied access.

**Pi offline or disk failing.** Check power and wired connectivity before
changing settings. If DNS depends on the Pi, use the saved
[continuity procedure](home-security.md#client-dns-coverage-and-outage-recovery).
Use a console or independent management path. Preserve the old disk and
avoid further writes to suspect storage. Recover an exact snapshot on a
different, healthy target using the steps below. Verify the system in
isolation before retiring the original and switching clients. Recheck
private access, denied clients, DNS, files, schedules and alerts after cutover.

## What a backup captures

With no service list, the backup requires exactly one installed container for
every service in the desired selection. Use `--services` for a deliberate subset.
Before any pause, it checks that scope's project labels, images, bind sources,
expected filesystems, named-volume identities and writable mount policies.
Declare external mounts in [private storage settings](adding-a-service.md#module-contract).
The [core policy](../config/state-policy.json) and selected modules classify state.
Netdata's regenerable cache is excluded. Its configuration and library are included.

Library backups include imported comics, their page positions and private
notes. Allow space to stage the extra data and close uploads before taking
a backup. Check a book and its last page during an isolated restore.
Offline phone files remain independent. [Chat](../modules/chat/README.md)
has no saved transcript. Its downloaded model and socket are excluded.
Before starting a recovered selection with Chat, verify or prepare the
matching file using `./pi prepare-chat --download` in the matching reviewed
checkout. Keep recovery data isolated from the production network.

Arrange [DNS continuity](home-security.md#client-dns-coverage-and-outage-recovery)
before using `--allow-dns-interruption`. Keep an independent management session
because capturing Tailscale state pauses remote access too. Each service pauses
only for its own archives except Anime and TorrServer. When both writers
are included and running, they pause together so a new approval cannot slip
between the copies. The queue restarts first. Stop playback and submissions
before capture. Previously stopped services stay stopped.
The backup restarts the same container and checks its ID and native health
before processing the next service. With no native healthcheck it requires two
consecutive running samples. These checks have a two-minute retry window (four for Anime)
plus the last inspection. Test actual DNS resolution, remote access and logins
separately. Archive validation, hashing and upload happen outside the pause.
The manifest records a separate capture window per service.

A successful marker requires verified writer restarts and verification of the
exact restic snapshot ID. Any nonzero restic exit, including incomplete-source
exit 3, fails the job. Backups leave application keys and Tailscale identity intact.

## Configure the destination

Install a supported restic CLI on the host and on the recovery workstation.
The local recovery and retention fixtures have run with restic 0.16.4 and
0.20.0. The password and repository access must remain available when the Pi
and its DNS are unavailable. Keep an independent password-manager or offline
recovery copy.

Create `local/backup.env` as a regular file with mode 0600; edit it privately:

```dotenv
RESTIC_REPOSITORY=sftp:backup-user@backup-host:/srv/backups/home-pi
RESTIC_PASSWORD_FILE=/absolute/private/location/restic-password
```

The password file must also be a regular mode-0600 file. The parser treats dotenv as data and rejects arbitrary command variables. Supported credential keys are `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_DEFAULT_REGION`, `AWS_REGION`, `AWS_ENDPOINT`, `B2_ACCOUNT_ID`, `B2_ACCOUNT_KEY`, `AZURE_ACCOUNT_NAME`, `AZURE_ACCOUNT_KEY`, `AZURE_ACCOUNT_SAS`, `GOOGLE_APPLICATION_CREDENTIALS`, `RCLONE_CONFIG`, and `RESTIC_CACERT`. Provider configuration files and TLS/SSH trust must be prepared separately and kept private. Do not put passwords into command arguments or turn on shell tracing.

The script accepts network repository prefixes `sftp:`, `s3:`, `rest:`, `azure:`, `gs:`, `rclone:`, and `b2:`. **A network prefix does not prove physical separation**: the owner must verify that the destination is off the Pi's disk, failure boundary, and power supply as appropriate. Back up router configuration separately where the router supports it.

Initialize the intended repository once using the restic CLI and private password file, for example:

```bash
restic --repo sftp:backup-user@backup-host:/srv/backups/home-pi \
  --password-file /absolute/private/location/restic-password init
```

The maintenance scripts deliberately never initialize a repository automatically. First test restoration with disposable data. `--allow-local-repository` explicitly permits an absolute filesystem repository for fixtures; its marker is labelled `local_test_only` and cannot satisfy off-device backup alerts.

## Run and schedule backups

Use `./pi backup MODULE` to include a module and its dependencies. In
particular, `./pi backup anime` covers Library and Media together. Use
`--services` instead for an explicit list of services. Mixing those
forms is rejected. Run `./pi backup --help` to check syntax before setup.

Keep private settings, credential files and deployment records unchanged during
a backup. A changed configuration or stale running secret mount stops capture.
A broken settings file can also block a paused service from restarting. Check
[writer recovery](#recover-an-interrupted-backup) first in that case. Use
[password rotation](../modules/media/README.md#change-a-media-password) to
change owner or playback logins between backups. Protect older copies too.

```bash
./pi backup health --json
./pi backup --allow-dns-interruption --json
./pi backup snapshots
```

Use the second command for a complete capture after confirming the maintenance
window, and `snapshots` to list available snapshots without sourcing
`local/backup.env` into your shell. Allow enough free space for all selected archives on the staging disk.
The private directory `local/backup-stage` (0700) holds mode 0600 files until
upload or handled failure. A fresh job refuses leftover staging.

The encrypted snapshot contains `manifest.json`, per-mount tar files, `.env`, and present regular private configuration files declared by `PRIVATE_CONFIG` in `scripts/backup.py`, including selection, route ownership, enrollment, storage, manual baseline evidence, deployment/update markers, and backup settings. External credential files are intentionally not the sole contents of this backup; keep their independent recovery copies. Manifest source paths, private configuration, and archives are encrypted together. The redacted completion marker is `local/last-backup.json`.

The manifest and restore report distinguish the checkout's `source_commit`
from each service's `installed_source_commits`. A pre-update snapshot includes
the previous revisions verified by the updater. Routine captures include only
known revisions whose recorded image ID matches inventory. Missing entries,
including those in older snapshots, remain unknown. A checkout may already
contain the candidate revision. Match the installed version to the data before
attempting rollback.

Each verified backup updates `local/last-backup.json`. Only a successful network
snapshot covering the entire desired selection also updates
`local/last-full-backup.json`. A partial backup, including one triggered by a
scoped update, leaves the last full record intact. The next complete network
backup creates this new record. Never copy a partial marker into it.

Use `./pi doctor --summary` to check its age and coverage. The record describes
the snapshot when created. Verify it still exists before retention changes,
and prove physical independence and application recovery separately.
Schedule a [daily backup](operations.md#backups-and-freshness) after a restore
drill, then verify the first scheduled snapshot and [missed-check alerts](monitoring.md).
No schedule or notification destination is installed automatically.

## Recover an interrupted backup

Before stopping a running writer, the backup saves its project, service and
exact container ID in private `local/backup-writer.json`. A joint capture lists
TorrServer in `companions`. Verify both IDs and recover the queue before
Anime. During this window
SIGINT, SIGTERM and SIGHUP request cancellation. The process attempts to
restart and verify that writer before leaving. A forced kill, power loss or
failed restart can leave the record in place. It blocks subsequent backups.

1. Confirm the original job has exited. Use independent management and the
   saved DNS fallback if needed. Check the private record on the intended host.
2. Compare its full container ID, project and service against the
   [private inventory](setup.md#existing-installations). Verify the actual
   mounted data and image before starting anything. Stop here on any mismatch,
   an unavailable disk or an intentional service stop by another operator.
3. If that exact previously running container is still stopped and recovery is
   authorized, start only that container with `docker start EXACT_CONTAINER_ID`
   using the verified local daemon. A record can survive a successful restart,
   so leave a running container alone.
4. Run `./pi doctor --services SERVICE` for the recorded service and verify its
   real client path. The interrupted-backup warning can remain until the record
   is cleared. Once recovery is confirmed, move that record and any leftover
   staging to a fresh private directory under ignored `local/` for review.
   Protect the unencrypted copies. Retry the backup in a new maintenance window
   and verify the complete snapshot.

## Preview retention

The [illustrated backup example](guide/index.html#backup) needs the 02:00 full
snapshot even after an 08:00 monitoring-only capture. Both can have identical
host and path metadata. Group by tags too so each scope keeps its own history.
Full snapshots carry `home-pi-full`. Partial snapshots carry `home-pi-scoped`
and a tag identifying the service set. Pre-update snapshots also carry
`home-pi-rollback` and are retained until reviewed separately.

Run `./pi backup forget` to preview the classified sets. Review **every ID**
it would remove against `./pi backup snapshots`. Check that your last verified
full backup and rollback points will survive. After a successful restore
drill, replace `REVIEW_CODE` with the exact code from this preview.

```bash
./pi backup forget
./pi backup forget --apply --review REVIEW_CODE
```

Use the same retention counts for both commands. Apply recomputes the
project, policy and lists of retained and removed IDs. Any change requires
a fresh review. Only the listed IDs go to restic for deletion. An unreadable
or missing private full-backup record, a missing protected snapshot or a
planned rollback deletion stops the operation. Verify an off-device full
backup before retrying. Never manufacture a completion record.

Retire any older policy that filters by `home-pi` alone. The preview excludes
legacy snapshots carrying only that tag. Review those individually against the
encrypted manifest. Confirm the last full ID and every rollback ID you still
need remain available before any separately approved retention or prune action.
Prove a restore first. `restic check --read-data` verifies pack contents and
`--read-data-subset=1/5` limits the scan. Application usability needs its own
test. See [restic backup](https://restic.readthedocs.io/en/stable/040_backup.html),
[restore](https://restic.readthedocs.io/en/stable/050_restore.html) and
[retention](https://restic.readthedocs.io/en/stable/060_forget.html).

## Restore to a fresh quarantine

![Illustrative recovery of a dishwasher manual from the full backup into a separate folder. The more recent backup only covers monitoring.](guide/art/backup-2.svg)

Select an exact 64-character snapshot ID from a verified backup marker or `restic snapshots --json`. The restore script refuses `latest`, shortened IDs, existing destinations, symlink ancestors, and production paths within the checkout.

```bash
./pi restore EXACT_64_CHARACTER_SNAPSHOT_ID \
  /absolute/new/recovery-directory --json
```

Restic restores and verifies the snapshot first. The script then verifies manifest structure, every archive checksum, and every tar member before extracting any service archive. Absolute paths, path traversal, links escaping their archive, link chains, duplicate entries, writes through symlinks, special devices, and FIFOs are refused. A failed restore remains quarantined for inspection. Archives that legitimately contain unsafe links require manual review; do not weaken automatic extraction rules to force them through.

Extracted data appears under `state/<service>/<mount-index>`. Ordinary file modes are preserved; non-root extraction intentionally does not change ownership. The original tar archives retain the authoritative numeric UID/GID and modes. Private configuration remains under `config/`; no live `.env`, bind mount, named volume, service, DNS listener, or Tailscale enrollment is overwritten or started.

## Prove application recovery and prepare cutover

1. Compare the manifest to the preserved deployment inventory: exact Compose project name, image ID/digests, each original bind path or named-volume identity, and configuration commit. Use the recorded image with its matching data. Reverting only the image can corrupt or fail against a migrated database.
2. Create an isolated test container with a unique name, fresh storage, bridge networking, no host Docker socket, no host network, and no production port mappings. Initialize empty test state from `archives/<service>-<index>.tar` via `docker cp` so numeric UID/GID ownership inside the tar is preserved (for example: `docker create --name restore-drill-freshrss --network none PINNED_IMAGE` followed by `docker cp /absolute/new/recovery-directory/archives/freshrss-0.tar - | docker cp - restore-drill-freshrss:/var/www/FreshRSS/data` or extracting with `tar --numeric-owner -xf archives/freshrss-0.tar -C FRESH_MOUNT`); do not recursively chown all services to one UID.
3. Pi-hole: verify configuration/database integrity in isolation, then permitted and fixture-blocked DNS answers over UDP and TCP from an intended test client. Keep production DNS working through the continuity plan. Local native health alone is insufficient.
4. Tailscale: inspect the preserved state and ensure recovery access exists. Keep restored identity quarantined; do not start a duplicate enrolled device alongside the original. Perform an explicit identity cutover only on the chosen replacement host and verify allowed/denied tailnet paths.
5. Uptime Kuma: verify monitors and notification settings against the matching version. Speedtest: preserve its APP_KEY and confirm history is readable. Portainer: confirm its `/data` state without granting an isolated test access to the production Docker socket. Homer: confirm user links/config. Netdata: confirm configuration/library recovery; cache history was deliberately excluded. Webtop: check the desktop profile with private access and the separately validated VPN namespace.
6. Optional module state: follow each selected module's restore procedure. For [reading](../modules/reading/README.md), verify refresh, subscriptions, read/star state, export and authentication; OPML alone is not a complete backup. For [Home Assistant](../modules/home/README.md#retention-backup-and-recovery), verify owner login and configuration while isolated from real devices. For [Syncthing](../modules/files/README.md#backup-restore-and-disable), isolate the restored device identity from peers and verify files independently of sync.
7. Record the actual result, time, image references, checks performed, and remaining gaps. Only after the application drill passes, arrange a service-by-service production cutover with a current backup and a way back to the previous image **and matching data**. Never use `down -v` or a broad prune to recover state.

The local fixture test covers an encrypted restic repository, exact-volume inventory, archive ownership metadata, safe extraction, failed-copy/upload service restart, and checksum/path rejection. Live application recovery, a replacement Pi/disk, off-device endpoint ownership, router restoration, and household DNS/tailnet checks remain deployment evidence to collect.
