# One useful home automation

Home Assistant brings compatible devices into one place. Start with one job:
a room sensor on a dashboard, a motion-triggered light, or a smart plug's energy
history. Choose the actual device and integration before relying on it.

This optional `home` module runs **Home Assistant Container**, not Home Assistant
OS. It keeps the existing Pi operating system, DNS and Tailscale. Container does
not include Home Assistant's OS app manager. MQTT, ESPHome, Zigbee and cameras
are not installed automatically.

**Looking for your personal list?** Open [Library → Home](../anime/README.md#one-bookmark).
That tab and the shared Homer dashboard work without Home Assistant.

## Prepare and enable

Complete the baseline [TODO](../../docs/TODO.md), off-device backup/restore and
[capacity review](../../docs/operations.md#retention-and-capacity) before live
enablement. Verify ARM64 Linux, actual RAM/storage and a working recovery path.
If this is already installed outside the module, inventory and review its exact
mount/project/ownership migration first; do not create a replacement identity.

**From a phone**, run `./pi guide --from-phone --add home` over LAN SSH on
the [supported phone setup](../../docs/phone-setup.md#add-one-optional-app-from-your-phone).
The guide handles startup and route publication. When prompted, use the
login and proxy steps below in a second SSH session, then return to the guide.

**For manual setup**, run the following from the Pi checkout.
As the checkout owner, create the new private state directory only if it is not
already present (`install -d -m 0700 home-assistant/config` on Debian). Retain the
permissions and ownership of existing state. Review expected external disks in
`local/storage.json` if this path resolves onto external storage.

```sh
./pi plan --enable home
./pi pull home
./pi enable home
./pi doctor --services home-assistant
```

These commands have distinct purposes: plan checks configuration, pull fetches
the pinned image, and enable starts only this module. First startup may take
longer than the bounded readiness window on the actual Pi; a failed enable keeps
the data and restores the previous selection. Investigate privately and retry
after resolving the cause. It never restarts core services to retry this app.

## Private enrollment and access

1. Set a temporary local SSH forward from `127.0.0.1:18123` on your phone
   to `127.0.0.1:8123` on the Pi. On a personal computer, the equivalent is
   `ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18123:127.0.0.1:8123 USER@PI`.
   Use the verified SSH login and address. On that device, open
   `http://127.0.0.1:18123/`.
2. For a new installation, complete the owner-account wizard with a unique
   password. If an existing account is missing, pause and check the mounted
   state. Keep credentials, device keys and tokens private.
3. Configure reverse-proxy trust in `home-assistant/config/configuration.yaml`
   (Home Assistant Container configures reverse proxies in YAML, not in the
   `Settings > System > Network` UI). Use the exact `home` bridge gateway IP
   shown by the phone guide. For manual setup, replace `PROJECT` with
   the verified Compose project name and run
   `docker network inspect PROJECT_home --format '{{(index .IPAM.Config 0).Gateway}}'`.
   Back up the file and merge the settings under a single `http:` key.

   ```yaml
   http:
     use_x_forwarded_for: true
     trusted_proxies:
       - 172.19.0.1  # Replace with the exact observed PROJECT_home gateway IP
   ```

   Trust only the observed peer. If you edited the file, restart just Home
   Assistant using `./pi recreate home` with unchanged image pins. Confirm
   login through the forward again. Recheck the gateway if the Docker network
   is recreated.
4. Verify that a signed-out browser cannot see the dashboard. Sign out and
   close the forward. Confirm the local URL stops working. **In the phone
   guide**, resume at its verification prompts. **For manual setup**, review
   the device grant for TCP 8451, run `./pi access enroll home-assistant`,
   inspect `./pi access plan home-assistant`, then run
   `./pi access apply home-assistant`.
5. Test the private [bookmark](../../docs/access.md#who-can-open-what)
   and denied devices. Only add a Homer card if you intend to share the
   link. Never enable public Funnel or a router port forward.

The local healthcheck is HTTP liveness only. It does not verify enrollment,
WebSocket use, proxy trust, device discovery, automation or notifications. Check
normal UI/WebSocket use from the allowed personal client separately. Keep 8123
unchanged in the application's HTTP settings so the declared backend stays valid.

## Add the first device

![A sample wet sensor under a sink creates a notice inside Home Assistant. Phone alerts require separate setup.](../../docs/guide/art/leak-2.svg)

The app uses an isolated bridge and no privileged mode, host networking, Docker
socket, radio or host D-Bus mount. Add a compatible IP-based integration manually
using the device's actual address. LAN multicast discovery does not cross this
bridge automatically; private HTTPS access does not forward discovery either.
Devices that must initiate a connection to the app need a separately reviewed
network path. Do not open admin access to every guest/IoT device to make it work.

Pick one integration with documented local support, give the device a stable
address, add one dashboard card and one harmless automation in the native UI.
See [everyday examples](../../docs/household.md#try-one-useful-automation)
for a moisture notice or a bedtime lamp control. Keep a physical fallback and
verify the dashboard when the device is unavailable or its report is stale.
Test its trigger, expected result, reconnect and app restart. Notifications need
their own owner-selected destination and actual receipt test. Do not create an
automation affecting heating, locks or other critical equipment as a first test.

Radio-dependent integrations remain pending until a specific adapter and owner
are chosen. A future change may pass one stable `/dev/serial/by-id/...` device
with tested permissions. Do not add all `/dev`, `privileged`, MQTT or a second
radio owner by default. Keep firmware compilation off this DNS host if it causes
resource pressure.

## Retention, backup and recovery

The entire `home-assistant/config` bind is essential stop-consistent state:
accounts, integrations, secrets, `.storage`, automations and recorder database.
No cache exclusion is assumed. Use `./pi backup home` for the selected module;
verify the off-device destination and app restoration using [recovery](../../docs/recovery.md).
Review recorder retention for the actual sensors; keep its database and backups
within the [capacity targets](../../docs/operations.md#retention-and-capacity).
Docker logs are bounded separately from the app's own files/history.

Restore with the matching pinned image into a quarantine target. Start a restored
fixture on an isolated network without radio or real-device access; verify login,
dashboard and automation definitions before any deliberate production cutover.
A restored automation must not run against the same live equipment as the
original. Use [reviewed updates](../../docs/updates.md) for image changes;
rollback after a database migration needs matching data, not just an older image.

`./pi disable home` removes its owned route and stops only this module; data
remains. Record the effect on device behavior first. Re-enable uses the retained
identity/configuration. Core DNS/Tailscale container IDs must remain unchanged.

## Live acceptance

- [ ] Owner login, HTTPS trust, WebSocket UI and denied clients verified.
- [ ] One selected real device reports locally and one useful automation works.
- [ ] App/device restart and reconnect behavior verified.
- [ ] Off-device backup restores usable configuration on an isolated target.
- [ ] Normal workload stays within measured Pi DNS, RAM, disk and thermal limits.
- [ ] Disable/re-enable preserves state and core container IDs.

These checks are NOT RUN until the real Pi, integration and test clients exist.
Keep dated private evidence in `local/`; update [TODO](../../docs/TODO.md) only
when observed.

Sources: [Container installation](https://www.home-assistant.io/installation/linux/),
[HTTP/proxy settings](https://www.home-assistant.io/integrations/http/), and
[the reviewed release](https://github.com/home-assistant/core/releases/tag/2026.12.2).
