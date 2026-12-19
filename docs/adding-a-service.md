# Adding a service

## Decide where a new idea belongs

![In the Reading example, disabling the app keeps its stories on disk. Check DNS, private access and the home page separately.](guide/art/extend-2.svg)

Before adding software, answer these questions in the module's operating note.

- Who uses it, how often, and what can they do when the Pi is offline?
- Can an existing app or native setting already do the job?
- What data leaves the device, who can access it and which permissions are necessary?
- Who handles updates, replacement batteries, disk growth and backup failures?
- How will you verify the result and remove the integration without losing data?

For example, try one sensor with the existing Home Assistant integration.
Run model training, firmware builds and indexing on another computer. Keep
untrusted experiments away from real identities, the Docker socket, household
data and management credentials. Use disposable data and isolated networks.
For a new module, record idle and loaded [capacity](operations.md#retention-and-capacity),
confirm DNS and private access from a personal device, then test disable and
re-enable before keeping it. Remove stale links, grants, pairing and alerts
deliberately when retiring an experiment.

## Module contract

Add a module only for a concrete household use. Start from `modules/_template`; its unresolved image placeholder prevents accidental deployment. A module consists of one authoritative `compose.yaml`, small `module.json`, secret-free environment examples, and an operating note. Adding a service does not require editing the installer or command dispatcher.

Compose owns runtime images, mounts, ports, networks, environment names, health checks, logging, and resource settings. Metadata owns module dependencies, HTTPS route intent, required secret names, and backup classification of writable container paths. Do not duplicate backend ports, bind sources, volume names, or image versions in metadata. `schemas/module.schema.json` describes the file shape; the standard-library validator also checks cross-file relationships.

1. Use a literal `repository:release@sha256:DIGEST` image reference. Verify Linux ARM64 support, run `python3 -B scripts/check_images.py --write` and review the [image lock](../config/images.lock.json). Include upstream links for the new image. Document health probes and authentication. Keep optional services off host networking.
2. Decide whether the service needs its own listener. An internal worker can use `"access": []` and no published port, like [Chat](../modules/chat/compose.yaml). For a user-facing app, bind the backend to loopback and reserve a unique private HTTPS port. Specify the app login requirement. The exact value `"auth": "tailnet"` permits publication without account enrollment. Verify grants before enabling it. Reserve `https+insecure` for a self-signed HTTPS backend on loopback.
3. Declare required secret names in metadata. Use the private root `.env` for settings and paths to mode-0600 Compose secret files. Keep examples secret-free. Never use `env_file` to import arbitrary private files. Disabled modules do not require their secrets.
4. Classify every writable mount as essential, history or cache with stop consistency. A cache is excluded from backup only when its `state` entry has a nonempty `reason`. Document how to rebuild it. Relative paths resolve from the root project directory.
5. Record expected external data filesystems in private `local/storage.json`, for example `{"mounts":[{"path":"/mnt/home-pi"}]}`. Optional numeric `device` is the filesystem's `st_dev` identity. An absent mount aborts changes; the command never creates a directory to mask the missing disk.
6. Run isolated tests and `./scripts/validate.sh`. Preview with `./pi enable MODULE --dry-run` without Docker. Then run `./pi plan --enable MODULE` on the target. It renders Compose read-only. Review `service_changes.enable` for new services and dependencies. The `services` list includes the entire proposed installation. Keep storage paths, route intent and resource settings private.
7. Verify [recovery](recovery.md) and review the private policy first. A route using tailnet authentication alone can be published during enablement. Run `./pi pull MODULE` to fetch the pinned images. Then run `./pi enable MODULE`. It validates the candidate, checks ports, starts only new services with `--no-deps --pull never` and waits for doctor. On readiness failure it attempts to restore the selection and stop new services, retaining data. Investigate any partial rollback before retrying.
8. Run `./pi doctor --services SERVICE --summary` using the actual service names. Complete [private sign-in](access.md#https-registration) before enrolling an app that requires login. Test the allowed and denied clients separately. Confirm the new module appears in the next full backup and restore a sample in quarantine.

When multiple services share a network namespace and need separate private
routes, declare one loopback TCP port per route on the network owner.
Use a YAML anchor on each port's `target` for the corresponding consumer's
`io.home-pi.serve-target` label. Each listener must match exactly once. See
the [media example](../modules/media/compose.yaml). Single listeners need no label.

`./pi disable MODULE` refuses an in-use dependency. It stops only removed services using the previous Compose file list, then updates selection. It preserves containers, bind data and named volumes. [Re-enable with the original pin and storage](access.md#return-a-disabled-app-to-service) before a backed-up update. Rolling back a schema migration can also require restoring matching data.

New installations explicitly choose `./pi init --preset standard` (core plus health) or `--preset core`. Existing installations use `./pi init --existing` to import deployed service labels and preserve previously enabled functionality; unknown services block import for review. Never infer a migration from the new-install preset.

Use `./pi backup MODULE` for the module and its dependencies,
`./pi doctor --services SERVICE` for the named services and `./pi status`
for redacted status. Check [update scope](updates.md#choose-an-update-scope)
before planning maintenance. Add dashboard links and monitors separately.

For regression checks like the home/files modules, reuse `tests/module_fixture.py`
for dummy Compose models and fake lifecycle commands. Keep upstream runtime
smoke checks isolated from household devices and identities; they establish only
their recorded scope.

Prove feed refresh and read/star state restoration for the reading module before relying on it. Hardware-dependent modules and actual network isolation remain pending until their devices and clients exist. Static validation is not live deployment evidence.
