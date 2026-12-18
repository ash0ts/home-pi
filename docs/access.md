# Private service access

All web backends default to `127.0.0.1`. One Tailscale Serve owner provides
private HTTPS. Loopback alone is not a route through the Pi's Tailscale IP.
Keep SSH/console access while replacing old URLs. Serve registration is distinct
from application login and allowed/denied client verification.

| Service | Backend | Private HTTPS port | Allowed clients/auth |
| --- | --- | --- | --- |
| Pi-hole DNS | Host TCP/UDP53, local-network requests | None | Intended LAN clients under router/host policy; remote DNS opt-in separately |
| Homer | Loopback HTTP8080 | 443 | Granted tailnet devices; no app login |
| Pi-hole admin | Loopback HTTP8081 | 8443 `/admin/` | Granted admins + Pi-hole password |
| Uptime Kuma | Loopback HTTP3001 | 8444 | Granted users + app login |
| Speedtest | Loopback HTTP8765 | 8445 | Granted users + app login |
| Netdata | Loopback HTTP19999 | 8446 | Granted admins; use application access controls when configured |
| Portainer | Loopback HTTPS9443 | 8447 | Granted admins + enrolled app login; privileged Docker management |
| Dozzle | Loopback HTTP8888 | 8448 | Granted admins; Docker log access; optional upstream auth |
| FreshRSS | Loopback HTTP8082 | 8450 | Granted users + enrolled app login |
| Home Assistant | Loopback HTTP8123 | 8451 | Granted users + enrolled app login and exact proxy trust |
| Syncthing GUI | Loopback HTTP8384 | 8452 | Granted admins + enrolled GUI login; sync transport separate |
| Webtop | Loopback HTTPS3002 | 8449 | Granted users + Webtop password; browser privacy is a separate gate |

The external URL is `https://ACTUAL_NODE.ts.net:PORT` (443 may be omitted).
Remote DNS is a separate opt-in [network setup](network.md#use-pi-hole-while-away).
No public Funnel, router forward, exit-node, or subnet-route configuration is
created. `home.arpa` names do not acquire tailnet certificates.

## Who can open what

![In this example the resident can reach Home. Tailscale blocks a direct link to Pi-hole administration.](guide/art/access-2.svg)

Start from the [standard example](../config/tailscale-policy.example.json).
Use separate identities. Keep owner bookmarks private. Anyone allowed to
open Homer can read its configuration. Test direct URLs even for hidden links.

| Person | Standard access | Optional access |
| --- | --- | --- |
| Owner | Homer, Pi-hole administration, Kuma | Selected apps and administration, one grant at a time |
| Household member | Homer with everyday links | Home Assistant with an individual non-admin login after reviewing what it can control |
| Visitor | Router guest Wi-Fi and internet only | No Pi or tailnet access |

For core-only setups omit Kuma's port and acceptance test. For Home Assistant
or Sync settings, merge only the selected service's grant and tests from the
[app examples](../config/tailscale-apps-policy.example.json). Only the owner
gets Sync settings. Pairing traffic needs a separate review. Grant other
services individually. Keep [DNS](network.md#use-pi-hole-while-away) opt-in.
If a DNS user also has a household role, update that identity's port 53 test
to match the intended policy and test both transports.

These are fragments. Save the current policy privately, preserve unrelated
entries and check for broad grants. Use an existing denied identity for the
negative [policy tests](https://tailscale.com/docs/reference/syntax/policy-file).
The `deny` assertions test the combined rules. They do not revoke access.
Test guests on guest Wi-Fi with Tailscale off. No visitor account is needed.

## Selection and migration

New configuration selects core plus the `health` module. Diagnostics,
administration, browser, reading, home, and files modules are opt-in. One ignored
`local/selection.json` is authoritative; inherited `COMPOSE_FILE` and
`COMPOSE_PROFILES` are rejected. Raw `docker compose` starts core only; managed
commands apply the selection and preserve the recorded project name.

Each selected module contributes one ordered Compose file. Inactive modules are omitted entirely, so they need no credentials.

For migration, run `./pi init --existing` after inventory and private
configuration. It checks known service groups, including stopped containers,
and refuses unknown services. A saved selection is compared with the inventory
and preserved on disagreement. Investigate deliberately disabled apps before
resolving a difference. This command leaves containers alone. For a new core-only
installation use `./scripts/select.sh init --preset core` before configuring.
The old Watchtower container needs the explicit retirement step in the update
workflow; excluding its profile does not prove it stopped.

### Return a disabled app to service

Use `./pi plan --enable MODULE` to review the candidate, then check the
previous container, image and mounts against the [inventory](setup.md#existing-installations).
Enable checks the running Tailscale container for unexpected listeners on
reserved ports even if no private hostname is saved. Resolve any conflict
before starting the app. Enable also checks the stopped container's
image pin and writable mounts before creating directories or starting services.

- A first start accepts a new or empty essential bind directory. Without an
  installed container, an existing essential named volume or nonempty essential
  directory needs a migration review, even if nobody enrolled the app. Leave
  that state in place. Recover its original image and ownership from your
  inventory and verify a copy in quarantine before any explicit cutover.
  A disposable cache alone does not trigger this check.
- If the pin or storage changed, keep the old data and container intact.
  Identify the reviewed revision with the previous pin and matching paths.
  Preserve a verified independent copy of the stopped state before migration.
  Re-enable with those matching definitions and verify the app before using
  the [scoped updater](updates.md) at the new revision. It captures a matching
  backup before recreation. If you cannot verify the old image or data identity,
  stop and [recover in quarantine](recovery.md#restore-to-a-fresh-quarantine).
- An old enrollment entry with a missing container or any empty essential bind
  directory needs review. Check the disk and original state first. Even a
  legitimately empty extensions directory needs fresh confirmation because the
  generic check cannot identify which directory contains the account. For a
  verified empty directory or deliberate replacement, keep the original backup
  and remove **only that service** from
  the private enrollment file before first startup. Reconfirm login in a tunnel
  and add it back only after setup. Existence checks cannot verify the actual
  account or detect every replacement of a database or volume.

## HTTPS registration

1. Keep an independent SSH or console session. From the confirmed Pi, run
   `./pi doctor --services tailscale --summary`. If already enrolled, preserve
   the node and its state. For a new node awaiting interactive sign-in, verify
   the `tailscale` container belongs to this project in your private inventory.
   In your own private terminal use the container's
   [Tailscale sign-in command](https://tailscale.com/docs/reference/tailscale-cli/up)
   `docker exec -it tailscale tailscale up --accept-dns=false` with the chosen
   Docker privileges. Open the one-time sign-in link privately on a trusted
   device. Keep it out of chat, shared logs and screenshots. Confirm the
   account and device before approving it. A node waiting for administrator
   approval needs that approval instead of a new login. Verify enrollment with
   the same doctor command. Copy the full node name ending in `.ts.net` from
   the admin console into private `.env` as `TAILNET_HOSTNAME`. Enable tailnet
   HTTPS as required by [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve).
2. Adapt the [chosen grants](#who-can-open-what) to real identities and the
   `tag:home-pi` tag. Review [device tags](https://tailscale.com/docs/features/tags)
   before applying one to the confirmed Pi. Replace broad pre-existing allow rules deliberately; adding
   narrow grants does not revoke broad ones. Test an explicitly denied identity
   in the policy editor and from a real client. SSH and remote DNS need separate
   intentional grants; preserve existing management until replacements work.
3. On your personal computer, open a temporary SSH tunnel. For the standard
   selection, replace `USER@PI` with the working login and address and run
   `ssh -N -L 127.0.0.1:13001:127.0.0.1:3001 -L 127.0.0.1:18081:127.0.0.1:8081 USER@PI`.
   Keep it open while you visit `http://127.0.0.1:13001/` for the Kuma owner
   account and `http://127.0.0.1:18081/admin/` for Pi-hole. Use the Pi-hole
   password from your private configuration. Close the tunnel with Ctrl+C
   when finished. Omit the first forwarding option for a core-only install.
   For another app use its documented backend port in a separate tunnel.
   Log in, replace any upstream default account credentials, and retain auth.
   Record completed services with `./pi access enroll SERVICE` (for example,
   `./pi access enroll uptime-kuma`), which updates mode-0600
   `local/access-enrollment.json` atomically while preserving existing entries.
   Use `./pi access unenroll SERVICE` after removing a route if an account is
   reset. This is owner confirmation, not an automated login test.
4. Run `./pi access plan`; review URLs and ports, then `./pi access apply`.
   Use `./pi access homer --yaml` to print ready-to-paste Homer cards for
   enabled household apps. Pending enrollment prevents a route
   from being published. The owner records each applied route in
   `local/routes-owned.json`, checks actual Serve state, and refuses collisions,
   unrelated subpaths, and public routes. It never calls `serve reset`.
5. Verify HTTPS trust and login from an allowed client, failure from denied
   clients, persistence after reboot, and all direct backend ports. Complete
   the IPv4/IPv6 matrix in [home-security.md](home-security.md).

Self-signed Portainer/Webtop backend TLS uses Serve's explicit
`https+insecure` mode only on loopback; browser-facing certificates are still
validated. Use a specific private `ADMIN_BIND_IP` and `ACK_LAN_ADMIN=yes` only
for a documented LAN exception. The automatic Serve path requires loopback;
LAN exceptions need separately implemented and tested TLS/access controls.
Wildcard/public admin bindings are rejected.

Pi-hole uses host networking and defaults to `local` DNS listening mode. The
reviewed remote-DNS path can opt into `all`; neither mode substitutes for tested
network segmentation/firewall policy. Docker-published ports may
bypass UFW; inspect Docker's actual firewall backend and effective IPv4/IPv6
rules, then test from separate clients. Portainer's Docker socket grants broad
host control. A `:ro` socket on Dozzle does not constrain Docker API methods.
Netdata retains its existing collector privileges pending collector-specific
host validation. Browser seccomp and VPN cutover are handled in its separate
layer; this access policy makes no browser egress guarantee.

Removing a route uses `./pi access remove --services NAME` and
only removes unchanged recorded ownership. If an operation reports partial
application, inspect private Serve and ownership state before retrying. Keep
old private configuration and the prior access path until acceptance passes.

## Review unexpected access

`./pi doctor --summary` compares selected HTTPS routes with the enrolled node,
service metadata, saved ownership and application enrollment. It also checks
reserved ports for disabled apps, even without a local ownership file. A listener
without required enrollment, a conflicting or public handler on a managed port,
a missing owned route or obsolete ownership fails the household review. A service
without an active or owned route shows `SKIP`. Unavailable live status stays
`NEEDS_CONFIGURATION`. Doctor never changes Serve. Its scope excludes unrelated
ports and the client's actual permissions.

After a failed module change, rollback targets only listeners confirmed
created or removed by that operation. A failed disable can restore previously
live routes. It leaves previously unpublished apps unpublished. A timeout,
concurrent edit or ownership-file failure can require manual review. Keep
an independent session and check both the node and the private files before
retrying, even if the previous module selection was restored.

1. From an independent management session, privately compare Serve status,
   `local/routes-owned.json`, `local/access-enrollment.json` and the route plan.
   An unexpected listener may still serve traffic.
2. If authorization is unclear, restrict access through the owner's reviewed
   policy first. Remove only a confirmed, unchanged owned route. Resolve
   unrelated or changed listeners with their owner. Never reset all of Serve.
3. Verify app login in a private tunnel before recording enrollment. Review
   and apply only the intended route. Check allowed and denied clients and
   run doctor again.
