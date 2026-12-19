# Architecture and capability boundaries

The router provides Wi-Fi, DHCP and internet access. A single Pi runs the
Compose project. Pi-hole filters DNS for the clients you select. Tailscale
carries private connections. Homer displays the links you choose. A power,
disk or network failure can affect every service on the Pi. See
[delivery and validation](implementation-status.md) for checks still needed
on your devices.

| Capability | Boundary and required evidence |
| --- | --- |
| LAN DNS filtering | Clients must actually use Pi-hole. DHCP, IPv6 DNS, secure/private DNS, and VPN overrides need client tests. |
| Remote DNS over Tailscale | Opt-in [network setup](network.md#use-pi-hole-while-away): reviewed DNS grants, listener acknowledgment and client resolver/loss tests. Does not change browser egress. |
| Private management | Selected HTTPS proxy listeners plus explicit tailnet permissions and application auth. Direct backends and host-network Pi-hole need separate checks. |
| Optional browser VPN | Webtop shares Gluetun's network namespace; UI publishes through that owner. Enabled only after explicit configuration and failure testing. |
| Personal media | A dedicated Media tunnel carries torrent traffic and Library provider requests. Test playback permissions, device denials and tunnel failure separately. |
| Private Chat | A local model answers through the owner Library. The model download and image pull need internet access during setup. |
| Subnet router or exit node | Not configured by this repository; requires separate topology, authorization, routing and client egress tests. |
| Whole-home commercial VPN | A separate router/gateway project. Setting router DNS to Pi-hole does not route application traffic through a VPN. |
| Monitoring | On-Pi checks report service problems while available. A full-host outage needs a tested off-Pi observer. |
| Recovery | Encrypted off-device state plus separately accessible credentials and verified application-state restore. |


## What must keep working

| Responsibility | Owner | During a Pi outage |
| --- | --- | --- |
| Wi-Fi, DHCP, internet and guest boundaries | Router | Clients stay on the same networks. DNS needs its own tested fallback. |
| Filtering, private access, health and recovery | Pi-hole, Tailscale, Kuma and encrypted backups | Use the offline instructions, independent management path and external observer. |
| Household tasks | Homer, selected applications and physical controls | Use local files, the offline handbook and manual switches. |
| Experiments | Isolated optional modules or another computer | A trial must be removable without changing core configuration, credentials or identities. |

Keep a recurring household task independent of experiments. Verify the
[fallback](home-security.md#client-dns-coverage-and-outage-recovery) before
adding dependencies. See [everyday use](household.md) for examples.

## Compose and configuration ownership

`docker-compose.yaml` is canonical. As a service becomes a module, its one
definition moves to `modules/<id>/compose.yaml`; never duplicate it in the root
or embed a second template in setup. Managed commands use an explicit ordered
local file list, one preserved Compose project name, and base-relative paths.
Inherited Compose file/profile settings cannot silently select another stack.
Managed runtime calls pin a local Unix socket for the command, including
binary archive copies. The CLI must run on the intended Docker host.

Keep actual images, mounts, listeners, health checks, and limits in Compose.
Module metadata supplies the facts Compose does not describe: stable identity,
dependencies, access intent, essential/history/cache state, consistency adapter,
required secret names, and operational expectations. No arbitrary shell hooks,
database, scheduler, or network management daemon belong in this contract.

The private selection in `local/selection.json` determines the active
modules. A standard installation starts the three core services and Uptime
Kuma. Other apps are opt-in. A migration inventories and preserves the existing
selection first. Disable dependent apps before their dependencies. Disabling
an app removes its owned routes, stops its services and retains its data.
Core DNS and Tailscale remain running.

Dashboard links and native monitor entries are maintained by the owner.
When re-enabling an app, check retained containers, image pins, writable
mounts and existing listeners before starting it. Route rollback touches
only changes the operation can verify. Preserve ambiguous state for review.

Configuration generation preserves valid existing secrets and application keys,
writes private files atomically with mode 0600, and keeps real values out of logs
and CI. Recreating the affected service applies environment changes; restarting
a container alone does not. Preserve mount paths, service UID/GID, named-volume
identities, and Tailscale state before contemplating any data migration.

## Access and privilege

Administrative backends default to loopback. [Phone setup](phone-setup.md)
reaches Pi-hole and Kuma through temporary SSH forwards and leaves **8443**
and **8444** unpublished. The [personal Mac setup](personal-setup.md) can
publish those ports for the Mac. Tailscale Serve gives each approved service
a separate HTTPS port. Device grants and application logins control who can
use it. Verify both with the [access checklist](access.md). Leave public
Funnel and router forwarding off.

Pi-hole remains host-networked during the initial migration, so its web/DNS
listeners require independent policy. Host and forwarded container firewall
paths differ; test both IPv4 and IPv6 from allowed and denied clients. See the
[H0 matrix](home-security.md#access-acceptance-matrix).

[Portainer](../modules/administration/README.md) has privileged access
through the Docker socket. Mounting a socket read-only does not restrict
Docker API methods. Keep the module off unless that access is intentional.

## Personal Library and playback

| Selected module | Connection | Data and permissions |
| --- | --- | --- |
| [Media](../modules/media/README.md) | Phone → queue on **8453**. Kodi → WebDAV on **8454**. | The owner manages the queue. The projector uses a separate playback login. TorrServer shares the dedicated `media-vpn` network. |
| [Library](../modules/anime/README.md) (`anime`) | Phone → owner gateway on **8455**. Requires Media. | Watch, Read and the private Home list share one owner login. The app has no external network. Its bridge uses the Media tunnel for provider requests and connects to the queue. |
| [Chat](../modules/chat/README.md) | Library → local Unix socket. Requires Library. | All Library owners can use Chat. The model container has no external network, additional listener port or Library data mount. |

Library's **Read** stores comics on the Pi. A [flight PDF](phone-setup.md#read-on-the-go)
is a separate copy on the reader's device. [FreshRSS](../modules/reading/README.md)
is an independent feed reader. The private **Home** list is separate from both
the Homer dashboard on 443 and the optional Home Assistant service.

## State, maintenance, and browser isolation

Backups inventory every enabled bind mount and named volume, including private
config, Pi-hole, Tailscale, Homer, application databases/configuration, Portainer,
and Netdata state. Cache exclusions are deliberate. Use a supported database
backup adapter or stop the affected writer; a live SQLite file copy alone is
insufficient. A restored Tailscale identity or production DNS must never be
started alongside the original during a drill.

A routine run requires the complete desired selection and verified storage.
The backup pauses one writer at a time, except that Library and TorrServer
pause together when both are in scope. This keeps pending approvals paired
with queue state. Verify recovery of each group before pausing the next.
Keep full, scoped and rollback snapshots in separate retention groups. Retain
the matching [runtime files](release-snapshots.md) for each deployment.
An [automatic check](diagnostics.md) covers runtime, backup, storage and
private routes. [Independent heartbeats](monitoring.md) cover loss of contact
with the Pi. The monthly owner review checks real devices and permissions.

Reviewed image versions and verified digests make updates reproducible. Retain
the source revision, previous images, snapshot, and application versions. Stop
the old Watchtower container explicitly during authorized migration; removing
YAML does not prove it stopped. Rollback may require matching database state.
Routine maintenance also covers OS/router/device support, updates, and reboot
recovery. Adding Renovate configuration does not install its external integration.

The optional browser design gives Gluetun ownership of the VPN namespace and
Webtop `network_mode: service:gluetun`. Keep DNS and Tailscale independent; host
Mullvad is a separately documented legacy mode until authorized cutover. Test
startup failure, tunnel loss, process failure, owner restart/recreation, fresh
DNS and IP-literal egress in IPv4/IPv6 from the browser namespace and the actual
browser. Readiness dependencies and a host public-IP check cannot establish
runtime fail-closed behavior. Browser DNS initially follows its declared VPN
resolver path; ordinary LAN Pi-hole upstream traffic is not automatically tunneled.

## Capacity and extensions

Bound logs, history, and maintenance transfers on the actual state filesystem.
Proposed operating thresholds leave 25% of physical RAM and 20% of data storage
free; these are targets to measure, not reservations or achieved benchmarks.
Measure DNS latency, pressure/swap, throttling, disk writes, and optional workload
interference before imposing caps on essential services. Shared-memory limits
are limits, not preallocated RAM.

[FreshRSS](../modules/reading/README.md) uses chosen feeds/OPML; acceptance covers
private login, retention, refresh and restored read/starred state.
[Syncthing](../modules/files/README.md) is available for explicitly paired personal
devices and selected folders, with independent backup; private GUI access does
not provide sync transport. [Home Assistant Container](../modules/home/README.md)
is available for a selected IP-based integration; no radios, MQTT or ESPHome are
installed automatically. Both modules use isolated bridges and loopback admin
backends, and stay disabled until selected.
Each extension inherits H0, access, storage, restore, monitoring, and performance
gates. Optional development can proceed in isolation while live owner checks
remain open.
