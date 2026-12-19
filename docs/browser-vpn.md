# Private browser VPN

Enable this module only if you want a remote Webtop desktop. Gluetun
routes that desktop through Mullvad WireGuard. [Media](../modules/media/README.md)
uses its own VPN. Library, the phone browser, Kodi and other household
traffic do not automatically use Webtop's tunnel. Review the existing host
routes and independent SSH or console recovery before a live cutover.

1. Back up the existing browser data and retain previous image identities.
2. Use a separate Mullvad device, key file and IPv4 address from Media.
   Save only the WireGuard private key in `local/wireguard-private-key`,
   mode 0600. In the private root `.env`, set
   `GLUETUN_WIREGUARD_KEY_FILE=./local/wireguard-private-key` and copy
   the matching IPv4 interface CIDR into `WIREGUARD_ADDRESSES`.
   Set a unique `WEBTOP_PASSWORD` for a new account. See the
   [browser settings](../modules/browser/.env.example). Preserve any
   existing credentials, PUID/PGID and `webtop/config` path.
3. Review `./pi plan --enable browser`. Validation checks the key file
   and address without printing them. Fetch reviewed images with
   `./pi pull browser`, then run `./pi enable browser` during the planned
   maintenance window. For a retained installation, [check enrollment
   first](access.md#return-a-disabled-app-to-service).
4. Test login through a temporary SSH forward from a trusted personal
   device's `127.0.0.1:13002` to the Pi's `127.0.0.1:3002`. Use
   `https://127.0.0.1:13002/` and verify the backend's self-signed
   certificate privately before entering credentials. Test streaming and
   [VPN behavior](#live-acceptance). Sign out and close the forward.
5. For private HTTPS, review a grant for only the intended device on TCP
   8449. Run `./pi access enroll webtop`, review `./pi access plan webtop`,
   then run `./pi access apply webtop`. [Check access](access.md) from
   allowed and denied clients. Keep the desktop link in private bookmarks.

Gluetun owns the only loopback port publication. Webtop shares its namespace. Compose waits for Gluetun health. On every launch, including a Docker restart without Compose, the desktop waits for HTTP 200 from the local VPN health endpoint. Run `./pi doctor --services gluetun webtop --summary` to check the current namespace and credential mount. Webtop's read-only resolver points to 127.0.0.1; Gluetun uses DNS over TLS. The private key uses a Compose file secret and joins the encrypted recovery bundle. IPv6 is disabled in this namespace; IPv6 VPN egress is unsupported. There are no broad outbound subnet exceptions. These are configuration properties, not proof of leak prevention. See the pinned release's [secret reader](https://github.com/qdm12/gluetun/blob/v3.41.3/internal/configuration/sources/secrets/reader.go), [DNS settings](https://github.com/qdm12/gluetun/blob/v3.41.3/internal/configuration/settings/dns.go), and [namespace guidance](https://github.com/qdm12/gluetun-wiki/blob/main/setup/connect-a-container-to-gluetun.md).

## Live acceptance

Use an isolated Pi or a maintenance window with independent management and DNS continuity. First establish working owner-controlled IPv4/IPv6 endpoints and an authoritative DNS fixture from another connection. Run requests **inside Webtop**, with fresh DNS names and matching authoritative logs/packet observations. A host public-IP request, unavailable endpoint, missing client tool, or failed TLS validation cannot establish blocking.

| Scenario | Required observation |
| --- | --- |
| Connected startup | Gluetun healthy before Webtop; authenticated browser works; expected VPN IPv4 egress and fresh DNS answer; IPv6 disabled. |
| Invalid credentials | In an isolated test configuration, owner fails readiness and new browser cannot start. Retain the real key separately. |
| Tunnel loss | While the actual tunnel is down, no home-ISP IPv4 egress or DNS bypass; test IPv6 too. Record recovery timing. |
| Gluetun process/container failure | Test the browser's remaining namespace. Kernel WireGuard may survive process failure; verify actual traffic rather than assuming tunnel loss. |
| Restart and recreation | Recreate both services; consumer references the current owner ID, then repeat connected/failure checks. |
| Client access | Allowed client authenticates; denied tailnet/LAN/guest/public clients cannot reach the intended protected paths. |

Record date, fault, exact container IDs, expected/actual results and packet/DNS witnesses privately. Missing IPv6 fixtures or ambiguous failures remain unverified. Live VPN operation, streaming, default-seccomp compatibility and this fault matrix were **not run** during repository implementation.

## Maintenance

Treat Gluetun and Webtop as one unit. For image changes follow the
[scoped update procedure](updates.md) with
`./pi update --revision CANDIDATE_FULL_COMMIT --module browser`. Replace
the placeholder with the reviewed 40-character commit. The updater backs up
and recreates both services. For configuration-only changes with unchanged
pins, take a matching backup first, then run `./pi recreate browser`.
Verify Webtop's `HostConfig.NetworkMode` is
`container:<current-full-gluetun-ID>` and repeat the live checks before
restoring access. The access manager checks the association at publication.

Existing selected Webtop installations need an explicit inventory/configuration migration because the browser module now owns two services. Preserve the enabled intent and state, configure the key/address, then perform the planned pair recreation. Never infer that old host Mullvad routing establishes the new browser route. Keep the old access path until verification passes. If importing a legacy installation with only Webtop, the importer deliberately refuses that partial module. After inventory and backup with the previous checkout, prepare mode-0600 `local/selection.json` with the inspected module IDs (including `browser`) and use the planned Compose invocation for the initial pair creation. The managed updater requires both containers to exist; it is for subsequent updates.

Disable preserves desktop state and credentials. Rollback after a data migration uses the previous image plus its matching restored data; never overwrite production state directly from a quarantine restore. Host VPN changes require their own topology review and live authorization.
