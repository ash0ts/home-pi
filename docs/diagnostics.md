# Diagnostics and evidence

## Start with the symptom

![Example of one phone with working Wi-Fi but failed name lookups because the selected Pi is unavailable.](guide/art/dns-1.svg)

Run `./pi doctor --summary` on the Pi for a short list of issues and the first
action. Use `./pi doctor` for every check or `./pi status` for the JSON report.
The summary and detailed views use the same exit codes. An incomplete household
review does not prevent individual apps from running.

| Symptom | First comparison | Next step |
| --- | --- | --- |
| One device cannot join Wi-Fi | Can a second device join the same network? | Check that client's saved network and the router's device list. Leave DNS alone. |
| Several devices lost internet | Compare wired access, the router's upstream status and a normal lookup with a directed Pi-hole lookup. | If the router is online and DNS fails, follow [DNS recovery](home-security.md#client-dns-coverage-and-outage-recovery). |
| Apps work at home but fail away | Compare Tailscale enrollment, the registered private URL and a signed-in browser on an authorized client. | Check [route conflicts](access.md#review-unexpected-access). Remote DNS is optional. |
| Only one app fails | Compare `./pi doctor --services SERVICE` with its private HTTPS page and application login. | Fix the failing layer. If the app is healthy, check client permissions and the saved link. |
| Everything slows down or the Pi disappears | Compare the [external heartbeat](monitoring.md) with local power, storage, temperature and free memory. | Use alternate access. Check [capacity](operations.md#retention-and-capacity) before adding load or scheduling another backup. |

## Detailed checks

Run `./scripts/doctor.sh` on the Docker host. It reads the configured project and
desired services, inspects narrow container fields, and prints controlled,
redacted observations. It never prints container environments, health logs,
upstream addresses, raw DNS answers, peer/device details, or owner evidence text.
Full production Compose output must remain private.

```sh
./scripts/doctor.sh --json
./scripts/doctor.sh --services pihole tailscale homer --wait 90
./pi doctor --operations --summary
./scripts/doctor.sh --home-baseline --json
```

`--services` limits the runtime scope to explicitly named enabled services;
omitting it checks the desired selection. Disabled/out-of-scope services are
`SKIP`. `--wait 0..300` retries transient readiness failures; each network probe
and Docker command has its own timeout, so wall-clock time can exceed the retry
window by the current probe pass. Missing non-enrollment configuration returns
promptly. There is no fixed startup sleep or full-stack restart.

Choose the check that matches the decision. Required checks with `FAIL` or
`NEEDS_CONFIGURATION` cause exit 1 in their scope.

| Decision | Command | What must pass |
| --- | --- | --- |
| Can the selected services run? | `./pi doctor --summary` | Runtime checks, including local probes and disk capacity. Other findings remain visible. |
| Should the [scheduled monitor](monitoring.md) send its check-in? | `./pi doctor --operations --summary` | All selected services, disk capacity, declared storage, backup coverage, writer recovery, Docker Engine and private routes. Service filters are refused. |
| Is the full household review current? | `./pi doctor --home-baseline --summary` | Runtime and automatic checks, observed firewall backend and all required owner and network observations. Run without a service filter for the full review. |

Automatic checks skip the manual evidence file and the firewall backend
observation. A supported daemon may omit that field. An overdue review still
needs attention, even when the scheduled monitor succeeds. Verify effective
rules, client denial, app login and restoration separately.

The [full backup record](recovery.md#run-and-schedule-backups) is assessed
against **all selected services**, even for a scoped runtime check. A missing
record stays pending. A record older than 36 hours or missing a selected
service fails the daily check. If `backup.writer` appears during maintenance,
wait for the active job to finish. A remaining warning needs
[interrupted backup recovery](recovery.md#recover-an-interrupted-backup).

## What is checked

Image-native health probes are retained. Dozzle uses `/dozzle healthcheck`;
Portainer is checked through its local HTTPS endpoint without assuming shell or
HTTP client tools exist inside the image.

- Selected containers exist and run; native/configured healthchecks are ready.
- Local HTTP backends respond; 401/403 is liveness only, not a successful login.
  Webtop and Portainer local self-signed backend probes do not verify external
  TLS trust. Verify private HTTPS and app authentication from clients separately.
- Pi-hole's effective `pihole-FTL --config dns.upstreams` matches the rendered
  `FTLCONF_dns_upstreams`. CLI output is normalized in memory, never displayed.
- Its effective DNS listener mode matches the declared `local` or acknowledged
  `all` mode; a match does not prove remote denial or household client coverage.
- Tailscale `BackendState` distinguishes pending enrollment from failure without
  dumping peer data. Identity persistence and denied-client tests remain live
  acceptance checks.
- Speedtest, Webtop and Syncthing mount-directory ownership matches declared PUID/PGID.
- Writable state filesystems meet the proposed 20% free threshold. Unreadable
  named volumes require a separate capacity check. Check `storage.mounts` for
  expected mount points and any configured device identities in `local/storage.json`.
  Undeclared hardware and the contents of a filesystem still need owner review.

Home Assistant and Syncthing use the same container/listener/HTTP checks. Their
device automations, proxy login and file synchronization require the separate
live acceptance in the [home](../modules/home/README.md#live-acceptance) and
[files](../modules/files/README.md#live-acceptance) runbooks.

Use [Pi-hole's configuration documentation](https://docs.pi-hole.net/ftldns/configfile/)
when interpreting environment-controlled values. Settings supplied through the
environment are controlled by Compose; edit private configuration and recreate
only the affected service to apply changes. Do not overwrite existing custom
dnsmasq configuration without inventorying it.

## Functional DNS probes

Set the following in private `.env`. Values shown are descriptions, not a usable
configuration; use an actual in-scope Pi address and configured fixture:

| Variable | Required value |
| --- | --- |
| `DNS_PROBE_SERVER` | Explicit IPv4 or IPv6 resolver address; missing means unverified |
| `DNS_PROBE_NAME` | Harmless permitted name with a public IPv4 A answer; defaults to `example.com` |
| `DNS_BLOCK_TEST_NAME` | Controlled name explicitly blocked for this probe client/group |
| `DNS_BLOCK_TEST_ADDRESS` | Expected IPv4 blocking answer, `NXDOMAIN`, or `NODATA` |

Install `dig` on the probe host. Doctor tests UDP and TCP, checks DNS status and
answers, and rejects empty successful responses for permitted resolution. A
blocked fixture must already be configured; doctor makes no Pi-hole changes.
`NXDOMAIN` and `NODATA` modes require the owner to establish that the fixture is
blocked; a nonexistent domain by itself is not evidence of filtering.

This probe establishes behavior from the doctor host for the declared resolver
and A record type. It does not prove household DNS coverage, AAAA behavior,
globally routable IPv6 exposure, browser private DNS, or blocked-client policy.
Repeat the [home-network matrix](home-security.md#access-acceptance-matrix) from
the specified clients, with both address families and direct/proxy endpoints.

## Private manual observations

Use `./pi review` to inspect the 10 baseline checks, `./pi review --record ID ...`
after completing a check, and `./pi review --renew` during the four-week review
to refresh timestamps on re-verified `PASS` entries:

```sh
./pi review
./pi review --record router_support router_access accounts endpoints
./pi review --renew
```

Observations live in ignored `local/home-evidence.json`, mode 0600, and are
included in encrypted backups. This file
contains conclusions only; put detailed redacted notes in `local/home-network.md`.
No credentials, account recovery codes, or browsing history belong in either.
Create an entry only after the named test/settings review is actually performed:

```json
{
  "schema_version": 1,
  "checks": [
    {
      "id": "router_support",
      "scope": "owner",
      "status": "NEEDS_CONFIGURATION",
      "method": "manual",
      "observed_at": "2026-10-05T00:00:00Z",
      "evidence_supplied": true
    }
  ]
}
```

Replace the example timestamp with the actual UTC observation time. Accepted IDs
and scopes match the inventory: owner scope `router_support`, `router_access`,
`accounts`, `endpoints`, `recovery`, `ongoing_operation`; network scope
`network_boundary`, `segmentation`, `dns_coverage`, `continuity`. Each scope covers
all applicable rows in that control, not one convenient passing client.

Doctor accepts `PASS`, `FAIL`, or `NEEDS_CONFIGURATION` manual observations no
older than 30 days and no more than five minutes in the future. Wrong scope,
automatic method, duplicate/unknown IDs, invalid schema, public file permissions,
missing entries, and stale observations remain `NEEDS_CONFIGURATION`. Essential
home controls cannot be silently skipped. Evidence free text is never echoed.
Retest immediately after relevant topology/account changes even if the date is
still fresh; the script cannot detect an unrecorded owner change.

JSON reports have `schema_version: 1`, `observed_at`, `runtime_scope`, `services`,
`runtime_ready`, `operations_ready`, `home_baseline_verified`, and `checks`.
A scoped run leaves `operations_ready` null. Automatic-only runs leave
`home_baseline_verified` false. Every check has `id`,
`module`, `scope`, `status`, `method`, `observed_at`, controlled `evidence`,
`next_action`, and `required`. These are dated observations, not certification.
