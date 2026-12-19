# Media and Anime release files

**New installations can skip migration.** Use the normal [Media setup](../modules/media/README.md)
and optional [Anime setup](../modules/anime/README.md). Run commands as the application
owner configured by `PUID`. Keep the private `local/` directory on persistent storage.

For an existing install, inspect `./pi inventory` privately. Check the
source path for `/etc/nginx/nginx.conf` on the Media gateway and for
`/app` on Library if enabled.

| Where those files live | Which procedure applies |
| --- | --- |
| `local/releases/<module>/<digest>/` | Use a [reviewed update](updates.md). All three phone kits use these paths. For a [v1 or v2 upgrade to v3](updates.md#from-a-phone-kit), leave the containers running. |
| `modules/anime/app` or `modules/media/nginx.conf` | Follow the one-time migration below **before** switching commits. |
| Missing, mixed or unexpected paths | Stop and [reconcile the inventory](setup.md#existing-installations) with the recorded deployment. |

Each Compose fragment pins the SHA-256 digest of its runtime files. The application,
gateways, resolver settings and disabled media helpers mount private copies under
`local/releases/<module>/<digest>/` read-only. A checkout change leaves those copies
alone, including during a backup restart. Never edit, move or clean the release
directories while any running or stopped container may need them. A host owner
or Docker administrator can still alter files. The managed commands check the
contents and permissions before reuse.

Use [reviewed updates](updates.md) for changes to images **or** these files. An
update to any Media or Anime service includes both modules when both are enabled.
The updater verifies the previous files, backs up the installed state off device,
then stages the new files before recreation. `./pi recreate` refuses changed pins.
Maintainers changing the runtime files should run `python3 -B scripts/releases.py --write`,
review both Compose diffs, run `./scripts/validate.sh` and commit the pins with
the source. This command changes tracked pins only.

Keep an independent copy of each deployed release through the recovery
window. The [backup](recovery.md#keep-these-off-the-pi) records release
identities and archives writable data. It omits these read-only files and
the optional [Chat model](../modules/chat/README.md#maintenance-and-recovery).

## One-time migration from direct checkout mounts

Use this only if the old containers mount files directly from `modules/`. Leave
the original module selection in place. If services have already been replaced
or their state is uncertain, reconcile the [installed inventory](setup.md#existing-installations)
before continuing.

1. **Before switching commits**, retain the installed full commit, image IDs,
   private configuration and original bind paths. Keep independent host access.
   Pause submissions and playback. Verify a recoverable off-device backup with
   `./pi backup anime --json` if Anime is enabled, otherwise `./pi backup media --json`.
   Remove published Media routes with `./pi access remove --services media-gateway torrserver`.
2. From the original checkout root, stop the selected Media containers without
   removing them or changing the saved selection. Confirm the stop in local
   inventory before changing commits.

   ```bash
   python3 -B - <<'PY'
   import sys
   sys.path.insert(0, 'scripts')
   from lib.config import command_lock, reject_root, run_compose
   from modules import selected
   reject_root()
   with command_lock():
       enabled = selected()
       if 'media' not in enabled:
           raise SystemExit('Media must already be selected.')
       names = ['media-gateway', 'torrserver', 'media-vpn']
       if 'anime' in enabled:
           names.insert(0, 'anime')
       run_compose('stop', *names, timeout=180)
   PY
   ```

3. Check out the reviewed candidate in place. Replace `FULL40` with its exact
   commit ID. Add `--previous-revision INSTALLED_FULL40` only if the deployment
   marker is missing and the original services all used that revision.

   ```bash
   ./pi update --module media --migrate-stopped-media --revision FULL40 --dry-run
   ./pi update --module media --migrate-stopped-media --revision FULL40
   ```

   The second command requires stopped legacy containers. It captures the
   original data without restarting a writer, verifies another off-device
   snapshot, then installs the selected services. The new socket directories
   contain no library data. Restore private routes only after checking the
   new [access rules](access.md) and separate owner and projector logins.

## Recovery

If migration failed before recreation, keep the original containers stopped.
Inspect `local/last-update.json` for the last phase, snapshot and installed
revisions. Fix the reported cause before retrying. If you need the previous
installation, return to the original clean checkout **before** starting any
checkout-mounted container.

If only readiness failed, resolve the reported checks at the exact candidate
commit and run `./pi update --reconcile`. Until then Media updates and
configuration-only recreation are blocked. A fresh backup of potentially
migrated data cannot stand in for the original rollback snapshot.

For a rollback after recreation, run `./pi stop-media` and keep the current state intact. Use
`./pi restore SNAPSHOT_ID /absolute/new/quarantine --json` with the exact
pre-update snapshot. Follow the [isolated recovery drill](recovery.md#prove-application-recovery-and-prepare-cutover)
with the recorded commit, images and private configuration. Match the
`torrserver` archive to `torrserver/config` and the optional `anime` archive to
`anime/data` using the manifest. Preserve numeric ownership, modes and all
unrelated services. Never point the old binaries at a migrated database.

For a deliberate cutover, keep the failed data separately and put the verified
matching copies at the original paths while the affected services are stopped.
Use the original checkout and project. For a previously pinned release, verify
its retained files against its Compose pins. With a legacy checkout keep the
new bridge and gateway stopped and all private routes withdrawn. Recreate
**only** the original names using the original checkout's managed Compose
arguments from `./pi plan` with `up -d --no-deps --no-build --pull never`
followed by `media-vpn torrserver media-gateway` and `anime` only if originally
enabled. For a pinned Anime installation include `anime-bridge` and
`anime-gateway` too. Verify the installed identities and reconcile only the
affected entries in `local/current-deployment.json` from the matching snapshot.
Keep legacy listeners private while diagnosing the failure and repeat the
security checks before restoring access.
