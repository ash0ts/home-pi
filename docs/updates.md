# Reviewed updates and recovery

Read the [ARM64 image review](image-review.md) before changing existing
monitors, logins or integrations. It lists the remaining package findings.
For an existing Media or Anime installation, follow the [release migration
and recovery instructions](release-snapshots.md) **before changing commits**.

An update applies a reviewed checkout to a group of running services. You
choose the release and check out the code. Home Pi verifies it, takes a
rollback snapshot, then replaces that group. Review release notes and the
ARM64 manifest for every changed image.

## Before changing the checkout

1. Keep a private copy of `./pi inventory`, the installed commits, deployment
   records and matching images. Check the project, bind paths and volume
   identities. Stop if the installed revision is unknown or a previous
   [update is pending](#recover-an-interrupted-update).
2. Verify a [full off-device backup and isolated restore](recovery.md).
   Keep the old code and images through the recovery window. Arrange
   independent access and DNS continuity before pausing core services.
3. If the project still runs Watchtower, retire it explicitly. Removing its
   YAML leaves the running updater active. The command verifies project and
   service labels, records the container ID, disables its restart policy
   and checks that this container stayed stopped.

```bash
./pi update --retire-watchtower --dry-run
./pi update --retire-watchtower
```

## From a phone kit

**Already on v3?** Skip this example. The [phone kit](phone-setup.md)
installs one snapshot. Its Git remote points to a local bundle, so `git pull`
cannot fetch a new release. Keep the original kit, checksum, branch and
bundle. Never run a newer kit's `--setup` over an existing install.

For **v1 or v2 to v3**, complete the checks above, then use your phone's SSH
session as the Pi owner. In `~/home-pi`, run `git status --porcelain --untracked-files=all`.
Stop on any output or error. Check `git rev-parse HEAD` against your saved
installed snapshot and deployment records. Fetch the public release without
changing the working files or replacing the original remote.

```sh
git fetch --no-tags --depth=1 https://github.com/ash0ts/home-pi.git \
  refs/tags/phone-kit-v3:refs/tags/phone-kit-v3
candidate=$(git rev-parse --verify 'refs/tags/phone-kit-v3^{commit}')
echo "$candidate"
git diff --stat HEAD "$candidate"
```

Stop if any command fails. Match all 40 characters to the **source commit**
in the [v3 release notes](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v3)
and review the changes. The installed snapshot ID differs even when the
files match. Once approved, switch in place. Use the same SSH session for
the commands below. If you reconnect, set and verify `candidate` again.

```sh
git switch --no-overwrite-ignore --detach "$candidate"
```

**Only if Library is already enabled**, pause submissions and playback. The next
update replaces **Library and Media together**. Keep the previous deployment
markers intact. They identify the installed snapshot automatically.

```sh
./pi update --module anime --revision "$candidate" --dry-run
./pi update --module anime --revision "$candidate"
```

Test Library as owner on the phone and playback as player on the projector.
Recheck denied devices. If Library was never enabled, use its
[first activation steps](../modules/anime/README.md#turn-it-on) instead.
This update leaves Chat's selection unchanged. If enabled, verify a short
reply after reopening Library.

Continue from the updated checkout with `./pi`. The phone guide expects
every selected service to match the same commit. After a scoped update
use the manual [app steps](phone-setup.md#add-one-optional-app-from-your-phone)
or [Chat steps](../modules/chat/README.md#maintenance-and-recovery).
Leave working DNS and remote access on their recorded revisions until
their own maintenance window.

## Choose an update scope

The updater requires the full commit at HEAD and a clean checkout, including
untracked code. Private ignored runtime files are expected. A dry run shows
the request only. It skips live checks, backups and scope expansion.

| Request | What the live update or recreation includes |
| --- | --- |
| `--services pihole` | Pi-hole only. Arrange fallback first and add `--allow-dns-interruption`. |
| `--module health` | Uptime Kuma. |
| Webtop or its VPN | Both Webtop and Gluetun. |
| Any Media or Library service | All selected Media and Library services, including the shared Media VPN. |
| `--module chat` | Chat and its Library and Media dependencies. |
| `--services private-chat` | Only the model service. Verify the [matching model](../modules/chat/README.md#maintenance-and-recovery) first. |

For a running Health module, replace `CANDIDATE_FULL_COMMIT` with the
reviewed 40-character commit.

```bash
./pi update --revision CANDIDATE_FULL_COMMIT --module health --dry-run
./pi update --revision CANDIDATE_FULL_COMMIT --module health
```

Only legacy services missing deployment records need
`--previous-revision INSTALLED_FULL_COMMIT`. Use the actual installed commit
from your retained records, available locally. Each service keeps its own revision and
image identity. For settings-only changes with unchanged image and release
pins, take a backup first, then use `./pi recreate MODULE_OR_SERVICE`.
Recreation skips the updater's automatic rollback backup.

## What happens during an update

Update core services separately from optional apps. Before changing
Tailscale, test independent management and local recovery access. The
updater preserves enrollment and identity.

The updater records the expanded group and refuses stopped or missing
containers before backup or pull. Reconcile the installation first. Only
the [legacy Media migration](release-snapshots.md#one-time-migration-from-direct-checkout-mounts)
accepts stopped predecessors.

1. Validate shell and Compose configuration, modules, access, keys, ownership,
   storage and actual mounts. Images need immutable `@sha256:` references.
2. Create and verify an encrypted network snapshot of that group, then
   pull the selected images. A local test repository cannot satisfy this
   check. Confirm that the destination is physically independent.
3. Recheck the checkout, settings, selection, active Compose secrets and
   rendered model before recreating the group with `--no-deps --force-recreate`.
   Changes during the backup or pull can abort recreation.
4. Wait for Compose health checks and run doctor on that group.
   `--wait-seconds` defaults to 300 and accepts 1–21600. Doctor can retry
   for up to 300 additional seconds. For database changes, allow time for
   migrations and inspect progress before intervening after a timeout.

The encrypted pre-update manifest retains the installed source revision for
each affected service separately from the candidate checkout revision. Keep
the matching snapshot through the entire recovery window. The
[retention preview](recovery.md#preview-retention) protects rollback snapshots.
If a disabled app has an older image, follow the [retained app procedure](access.md#return-a-disabled-app-to-service)
before running the scoped updater.

## Recover an interrupted update

Keep the mode 0600 records in `local/update-history/`, `local/last-update.json`
and `local/current-deployment.json` private. Before Compose can replace a
container, the updater saves the whole affected group under `pending` in
`current-deployment.json`. It keeps the verified snapshot ID, candidate
commit, previous commits, container and image identities and any mounted
release identities. Updating another service can change `last-update.json`
while the first group remains pending.

On older installations without a `pending` list, keep the entire private
update history in place. The updater checks it alongside the most recent
record. An earlier failure stays pending until a later success matches the
same attempt and the recorded installation agrees. A successful update for
another service cannot clear it. Backups include the reconstructed list in
the archived deployment marker and leave the live records untouched. If the
history was lost or conflicts with the installed state, verify the original
snapshot and installation in isolation before approving another update.

1. Check the recorded phase and run `./pi doctor --services SERVICE` for the
   affected services. A pull failure occurs before replacement. A wait timeout
   or a failed probe can leave newer code running and migrating data, even
   with an unchanged image. Check the application’s migration state before
   intervening. Preserve the records and the current data.
2. If the whole candidate group is running, fix any transient probe issue.
   At the clean candidate commit, run `./pi update --reconcile`. With multiple
   pending groups, pass `--reconcile --services` followed by **all** service
   names in one recorded group. This checks replacement, images, mounted
   releases and readiness before recording the new commits. Verify the
   affected client flows separately.
3. While a group is pending, updates, recreation and module changes touching
   it are blocked. Routine backups keep the data without assigning the old
   commits to it. Never bypass the check by deleting records or supplying
   `--previous-revision`.
4. If replacement is incomplete or the migration is uncertain, follow
   [recovery](recovery.md). Stop only affected writers, retain their current
   data and verify the original pre-update snapshot on a fresh isolated
   target. Match each service's restored data to its previous commit, image,
   mounted releases and credentials. Verify the project, mounts, ownership
   and clients before returning it to service. Once the rollback is verified,
   reconcile just that group's entries in `local/current-deployment.json`
   with the matching snapshot and archive its pending record privately.
   Preserve all unrelated deployment records and pending groups.

A restored old image over a migrated database is not a safe rollback procedure. Never use `down -v`, prune old rollback images automatically, or replace the entire stack to repair one optional service. A failed route or network check remains unresolved until the actual client tests pass.

`renovate.json` requests reviewable image/digest updates with automerge disabled; it does not install or authorize the Renovate GitHub App. After reviewing a Renovate bump and release notes, run `python3 -B scripts/check_images.py --write` to verify Linux ARM64 manifests from the registry and refresh `config/images.lock.json`. CI checks those records against the registries, validates all module models using dummy values, runs tests and linters, and scans for secrets. Keep untrusted pull-request code off privileged personal-data runners.
