# Private service access

**Using just your phone?** Follow [the phone setup](phone-setup.md#set-up-the-spare-from-the-phone).
Start with **Home** on 443. Use temporary loopback forwards over LAN SSH
for administration. Keep 8443 and 8444 unpublished. The table lists
available routes, including optional ones you can leave closed.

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
| [Media queue](../modules/media/README.md) | Loopback HTTP8090 | 8453 | Approved personal devices with the owner login. Enroll as `media-gateway`. |
| [Library](../modules/anime/README.md) | Loopback HTTP8092 | 8455 `/` | Approved personal devices with the owner login. Includes Watch, Read, private Home and optional Chat. Enroll separately as `anime-gateway`. |
| [Kodi playback](../modules/media/README.md#5-connect-kodi-over-wi-fi) | Loopback HTTP8091 | 8454 `/dav/` | Projector only, with the read-only player login. Enroll separately as `torrserver`. |
| Webtop | Loopback HTTPS3002 | 8449 | Granted users + Webtop password; browser privacy is a separate gate |

The external URL is `https://ACTUAL_NODE.ts.net:PORT` (443 may be omitted).
Remote DNS is a separate opt-in [network setup](network.md#use-pi-hole-while-away).
No public Funnel, router forward, exit-node, or subnet-route configuration is
created. `home.arpa` names do not acquire tailnet certificates.

## Who can open what

Choose one starting policy. Back up the current policy privately and keep
unrelated entries. Replace the sample identities and IPs before saving.

| Setup | Starting policy | What to allow |
| --- | --- | --- |
| Personal phone and Wi-Fi projector | [Phone example](../config/tailscale-phone-policy.example.json) | Phone on 443. Add the queue on 8453 and Library on 8455 when ready. Pair the projector on 8454 only. |
| Personal Mac as administrator | [Personal example](../config/tailscale-personal-policy.example.json) and [setup](personal-setup.md) | The Mac also gets admin access on 8443 and 8444. Keep work devices out. |
| Separate household accounts | [Household example](../config/tailscale-policy.example.json) | Follow the roles below. Review all devices signed in to each account. |

On a personal setup, use each device's actual Tailscale IPv4 address.
Omit unused grants and move unopened ports from `accept` to `deny` in the
matching tests. Adding a grant for your whole account or group can give
the projector access too. Check [overlapping permissions](https://tailscale.com/docs/reference/syntax/policy-file)
and retest when removing or replacing devices. Test ordinary LAN access separately.

Run `./pi access bookmarks` on the Pi to list matching, registered private
links and Kodi connection fields. It reads Tailscale Serve and local enrollment
and checks each media listener locally. A failed listener check hides its
address or Kodi fields. Review `./pi doctor --summary` before republishing. Test login and who can reach
each address separately. Keep the output private.

![In this example the resident can reach Home. Tailscale blocks a direct link to Pi-hole administration.](guide/art/access-2.svg)

### Household accounts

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

Use an existing denied identity for the negative
[policy tests](https://tailscale.com/docs/reference/syntax/policy-file).
The `deny` assertions test the combined rules. They do not revoke access.
Test guests on guest Wi-Fi with Tailscale off. No visitor account is needed.

## Another personal device

Start with your phone. Only add a device you would trust to manage **all**
of Watch, Read, Home and optional Chat. Library has one owner role. Leave
the projector on 8454 only. Keep shared, visitor and work devices out.

1. Sign into Tailscale on your personal tablet or laptop with MFA. Confirm
   its device and address in Machines. Save a private copy of your current
   policy. Add a unique host alias such as `owner-tablet` using that device's
   Tailscale IPv4 address, following the [phone example](../config/tailscale-phone-policy.example.json).
2. Add just this entry to the existing grants array
   `{"src":["owner-tablet"],"dst":["tag:home-pi"],"ip":["tcp:8455"]}`.
   Copy the other-device TCP test for the tablet. Move 8455 from its deny
   list to accept. Keep all remaining denials, including 8453, 8454, SSH and
   direct backends. Repeat the other-device UDP denial for the tablet.
   [Grants are additive](https://tailscale.com/docs/reference/syntax/grants).
   Review overlapping grants, ACLs, device shares and IPv6 before saving.
3. Run the policy tests. Confirm the private Library bookmark works from
   that device over a different network. Check it fails with Tailscale off,
   with the player login and on denied devices. Pin the same HTTPS bookmark.
   Revoke lost devices, remove their grants and check for saved logins and
   offline files as part of [lost phone recovery](recovery.md#when-a-phone-or-the-pi-is-lost).

## Selection and migration

New configuration selects core plus the `health` module. Diagnostics,
administration, browser, reading, home, files, media, anime and chat modules are opt-in. One ignored
`local/selection.json` is authoritative; inherited `COMPOSE_FILE` and
`COMPOSE_PROFILES` are rejected. Raw `docker compose` starts core only; managed
commands apply the selection and preserve the recorded project name.

Each selected module contributes one ordered Compose file. Inactive modules are omitted entirely, so they need no credentials.

The phone guide supports the standard installation plus Media, Library,
Chat, FreshRSS and Home Assistant. With other modules enabled or services
on different revisions, keep them in place and use the [manual setup](setup.md)
and the module instructions. Removing a working service to resume the guide
can interrupt other users.

For migration, run `./pi init --existing` after inventory and private
configuration. It checks known service groups, including stopped containers,
and refuses unknown services. A saved selection is compared with the inventory
and preserved on disagreement. Investigate deliberately disabled apps before
resolving a difference. This command leaves containers alone. For a new core-only
installation use `./pi init --preset core` before configuring.
The old Watchtower container needs the explicit retirement step in the update
workflow; excluding its profile does not prove it stopped.

### Return a disabled app to service

Use `./pi plan --enable MODULE` to review the candidate, then check the
previous container, image and mounts against the [inventory](setup.md#existing-installations).
Enable checks the running Tailscale container even if no private hostname is
saved. It stops before starting an app if a reserved port is occupied or a
different Serve listener already forwards requests to the app's backend.
Review any conflicts privately. Enable also checks the stopped container's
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
  verified empty directory or deliberate replacement, keep the original backup,
  confirm the route is removed and run `./pi access unenroll SERVICE` for
  **only that service** before startup. Reconfirm login in a tunnel
  and add it back only after setup. Existence checks cannot verify the actual
  account or detect every replacement of a database or volume.

## HTTPS registration

`./pi access plan SERVICE` reads the configured Compose model. The
`homer` and `bookmarks` commands also need configured services. These
commands reject `--dry-run`. For an offline preview of a change, use
`./pi access apply SERVICE --dry-run`. It shows the requested scope only.
Review the actual plan before publishing.

**Phone only** — run `./pi guide --from-phone` on a supported Pi
installation. Use the [phone forwards](phone-setup.md#set-up-the-spare-from-the-phone)
when prompted. The guide handles registration after confirmation. Use the
manual steps below if you are managing routes yourself.

The [Mac launcher](personal-setup.md#guided-setup-from-your-mac) can handle
first sign-in with a [single-use key](https://tailscale.com/docs/features/access-control/auth-keys)
and open the two local tunnels below. It passes the key through standard
input once and checks the resulting node name. You still approve the device,
adapt the policy and test the logins. If you prefer browser sign-in, use
step 1 below and reopen the launcher after enrollment.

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
3. Use the temporary local forwards above in your phone's SSH app.
   On a personal computer, replace `USER@PI` with the working login and
   address and run
   `ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:13001:127.0.0.1:3001 -L 127.0.0.1:18081:127.0.0.1:8081 USER@PI`.
   Keep it open while you visit `http://127.0.0.1:13001/` for the Kuma owner
   account and `http://127.0.0.1:18081/admin/` for Pi-hole. Use the Pi-hole
   password from your private configuration. Sign out and close both
   forwards when finished. Omit the first forward for a core-only install.
   For another app use its documented backend port in a separate tunnel.
   Log in, replace any upstream default account credentials, and retain auth.
   For optional services requiring a login, record completed setup with
   `./pi access enroll SERVICE` (for example, `./pi access enroll uptime-kuma`).
   Homer and Pi-hole have no enrollment step. The command updates mode-0600
   `local/access-enrollment.json` atomically while preserving existing entries.
   Use `./pi access unenroll SERVICE` after removing a route if an account is
   reset. This is owner confirmation, not an automated login test.
4. Review the URL and port with `./pi access plan SERVICE`, then use
   `./pi access apply SERVICE`. Without names, apply can publish every
   eligible service on first setup. Once routes are recorded, a blanket
   apply refuses to add another port. Name the new service explicitly.
   For phone-only setup publish just `homer` first.
   Use `./pi access homer --yaml` to print ready-to-paste Homer cards for
   enabled household apps. This includes selected apps even while their
   routes are unpublished. Add only links you tested and intend to share.
   Pending enrollment prevents publication. Apply compares every Docker
   binding on the publishing container with the selected Compose model. For example,
   publishing playback checks both the queue and playback bindings on Media's
   VPN container. The owner records each applied route in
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

Use `./pi access remove SERVICE` to remove an unchanged owned route.
Removing a route or disabling a module retains enrollment. Re-enabling
the module with a configured hostname can publish enrolled routes again.
To require a fresh login check for an enrolled service, remove its route, run
`./pi access unenroll SERVICE` and review the device grants.
If a change applied only in part, inspect private Serve and ownership state
before retrying. Keep the old private configuration and the prior access
path until acceptance passes.

## Review unexpected access

`./pi doctor --summary` compares selected HTTPS routes with the enrolled node,
service metadata, saved ownership and application enrollment. It also checks
reserved ports for disabled apps, even without a local ownership file. A listener
without required enrollment, a conflicting or public handler on a managed port,
a missing owned route or obsolete ownership fails the household review. A service
without an active or owned route shows `SKIP`. Unavailable live status stays
`NEEDS_CONFIGURATION`. Doctor never changes Serve.

Enable, apply and doctor check [Serve destinations](https://tailscale.com/docs/reference/tailscale-cli/serve)
on other ports too. Check every path, foreground session, named service,
TCP forward and public Funnel handler in private Serve status. Only the owned
root proxy may target a managed backend. A second route can give clients
access under a different grant. Remove only the conflicting route after
confirming who owns it. Unrelated listeners stay in place.

The automated check recognizes explicit local destinations such as a bare
port, `localhost` and loopback addresses. It does not resolve arbitrary DNS
aliases, trace another proxy, or test client permissions. Review these
separately. For disabled apps, doctor checks reserved HTTPS ports. Enable
checks the actual backend again before the service returns.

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
