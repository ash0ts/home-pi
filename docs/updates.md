# Reviewed updates and recovery

Read the [ARM64 image review](image-review.md) before changing existing
monitors, logins or integrations. It lists the remaining package findings.
For an existing Media or Anime installation, follow the [release migration
and recovery instructions](release-snapshots.md) **before changing commits**.

An update applies a reviewed, committed checkout to explicitly selected running services. It does not check out a branch, choose a new release, change router/firewall/VPN policy, or infer that an image downgrade can safely read a newer database. Review release notes and the actual ARM64 manifest for every pinned release/digest change.

Before the first migration, retain the installed project/container inventory, previous source revision, bind paths, named-volume identities, image IDs/digests, and a tested recovery procedure. Do not substitute the candidate checkout revision for the code that was deployed. Keep old images until the recovery window closes; avoid prune commands. If the old source revision cannot be established, review and document that migration gap before using the managed updater.

Retire the exact project Watchtower explicitly. The command verifies both Compose ownership labels, records the container identity, disables its restart policy, stops only that container, and verifies it stayed stopped. Deleting Watchtower from YAML alone does not retire the running updater.

```bash
./pi update --retire-watchtower --dry-run
./pi update --retire-watchtower
```

Choose and review the candidate checkout yourself. The updater requires a full commit matching current HEAD and a clean code tree, including untracked code. Private ignored runtime files are expected. `--candidate` is an alias for `--revision`.

```bash
# Replace both values with actual reviewed full 40-character commit IDs.
./pi update --revision CANDIDATE_FULL_COMMIT --previous-revision INSTALLED_FULL_COMMIT \
  --module health --dry-run
./pi update --revision CANDIDATE_FULL_COMMIT --previous-revision INSTALLED_FULL_COMMIT \
  --module health
```

`--previous-revision` is required only for legacy services without a recorded deployment marker (`./pi start` and `./pi enable` record clean initial commits automatically). Later updates preserve a separate source revision and exact image identity for each service, so an optional-service update does not falsely relabel core services as updated. If you only changed `.env` settings and image pins are unchanged, use `./pi recreate <module-or-service>` (`--allow-dns-interruption` for `pihole`).

The update validates shell/Compose configuration, selected module metadata, access, application keys, ownership, and storage. All affected images require immutable `@sha256:` references. Mutable tags and local build directives are refused. It then inventories actual mounted state, creates and verifies an off-device encrypted snapshot of the exact scope, pulls selected images, rechecks the reviewed checkout plus private configuration/active secret contents and the rendered model, and recreates only those services with `--no-deps --force-recreate`. A local restic fixture cannot satisfy this update gate. Editing `.env`, the selection, or an active Compose secret during a long backup/pull aborts recreation; fingerprints stay in memory and never appear in records.

Core DNS/remote access/portal and optional services require separate operations. Use explicit `--services pihole`, for example, when changing one core service. A Pi-hole backup/update requires `--allow-dns-interruption` after arranging the household continuity procedure. Tailscale changes require an independently tested management session and local recovery access. The command does not reset Tailscale enrollment or identity.

Services sharing a network namespace are updated together: selecting either the browser or its VPN namespace includes both. This prevents a recreated VPN container from leaving a browser attached to an obsolete namespace. The expanded service scope is recorded. Stopped or missing selected containers are refused before backup/pull so the updater cannot silently start disabled applications. Deliberately reconcile or enable those services first.

Readiness has two checks: Compose waits for the selected containers and their defined health checks, then doctor probes the affected service scope. `--wait-seconds` defaults to 300 and permits 1–21600 for a documented long migration window. For major Uptime Kuma/database changes, read the release-specific migration guidance and allow the necessary time; an early timeout is a failure report, not a reason to kill a still-working migration blindly. Doctor retries for at most 300 additional seconds.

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
