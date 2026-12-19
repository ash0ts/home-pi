---
name: home-pi
description: Set up, diagnose, maintain, recover or extend this home-pi household deployment. Use for private access, guest Wi-Fi, DNS, monitoring, backups, home automation, personal sync and repository handoffs.
---

# Work on home-pi

Keep this a small Compose deployment with a thin command layer. Prefer an existing command, native application setting or short runbook over another abstraction. Add automation only for a concrete repeated need; the owner explicitly asked to keep this project lean.

## Establish the current task

Read [AGENTS.md](../../../AGENTS.md), [remaining work](../../../docs/TODO.md) and [delivery evidence](../../../docs/implementation-status.md). Resolve these paths from this skill's directory. Check the working tree, current branch and PR status before editing. Do not replay the original implementation plan or append work to its merged stack.

For a resume request, identify the first unchecked item with available inputs and authorization. Treat a narrower user request as the scope; do not turn a small fix into a full infrastructure audit. Missing Pi access does not block independent repository work. Ask for the specific missing target or decision when it blocks the next live step; do not infer a host from credentials or unrelated local containers.

If an original card might hold data, start with the [read-only check](../../../docs/phone-setup.md#check-first). For a fresh spare, use [phone setup](../../../docs/phone-setup.md) or [first boot with a personal computer](../../../docs/setup.md#if-your-pi-is-not-set-up-yet). Once it is running, help confirm the device address and chosen login. Do not assume a default account or discover a target from unrelated local containers. New installations use the setup path; migration/import steps apply only to an observed existing deployment.

Repository edits, PRs and CI establish code behavior. They do not establish live deployment or authorize router/firewall/VPN changes, service interruption or notifications. Carry forward explicit authorization already given for the same operation; do not ask again merely because the session resumed. Follow AGENTS.md for secret handling and state preservation.

## Choose a household workflow

Start with what someone should be able to do, on which device, and what must
still work during an outage. Explain the next action in everyday language.
Use the checklist for evidence of completed work. For a design question, make
a recommendation from the household need even when hardware is unknown.

### Set up

Keep devices on the router's normal Wi-Fi. Keep DHCP and guest isolation there.
Use `./pi modules --catalog` to browse without configuration. Before startup,
confirm the host, storage, fallback access and independent backup destination.
Start the standard selection first. Resolve pending enrollment and DNS tests
with `./pi doctor --summary` without repeating startup. Test one personal
device, a denied client and DNS recovery before expanding. Use the
[household guide](../../../docs/household.md) for a private bookmark, guest card
and offline help. Keep administration in the owner's bookmarks.

### Diagnose

Compare one affected device with a working one. If Wi-Fi association fails,
check the router. If several devices lose internet, compare a wired client,
the router's upstream status and a known permitted DNS lookup. If only one
app fails, compare its local probe, private route and actual login. Check
power, temperature and storage for intermittent host failures. Follow the
[symptom table](../../../docs/diagnostics.md#start-with-the-symptom).
Use `./pi doctor --services SERVICE` to narrow a runtime issue. Never restart
the stack as a diagnostic step.

### Maintain

Use `./pi doctor --summary --home-baseline` on the intended host. Review the
last full backup against the whole selection, disk headroom, route conflicts,
device access and expiry, and the dates of manual checks. Investigate a
failed check before changing anything. Review pinned updates with matching
data and image rollback. Use [native alerts](../../../docs/monitoring.md)
only after the receiver and test delivery are authorized.

### Recover

Start from the [offline recovery steps](../../../docs/recovery.md#when-a-phone-or-the-pi-is-lost).
Establish independent access, restore the saved DNS policy if needed, and
identify the affected device or writer. Revoke a lost client separately from
the Pi's identity. Keep original storage intact. Restore into quarantine
and verify application data before any deliberate cutover.

### Extend

Name the household benefit, users, permissions, ongoing cost, fallback,
verification and removal steps. Try the built-in setting first. Use the
[module contract](../../../docs/adding-a-service.md) for a separate service.
Keep heavy or privileged experiments on another host. Prove scoped disable,
restoration, and unchanged DNS and remote access before relying on an addition.

## Find the relevant procedure

For a household walkthrough, start with the [illustrated guide](../../../docs/guide/README.md).
Use its paired drawings for everyday explanations and expand Technical notes
for the implementation. Keep examples separate from observed household state.
When a pictured workflow changes, update its two drawings and figure source
using the guide's rebuild instructions.

| Work | Read or use |
| --- | --- |
| Phone or Mac setup | [Phone guide](../../../docs/phone-setup.md), [personal Mac guide](../../../docs/personal-setup.md), [existing kit updates](../../../docs/updates.md#from-a-phone-kit) |
| Playback and personal apps | [Media](../../../modules/media/README.md), [Library](../../../modules/anime/README.md) (`anime`), [Chat](../../../modules/chat/README.md), `./pi access bookmarks` |
| Configure/start/migrate | [setup](../../../docs/setup.md), `./pi --help`, `./pi configure`, `./pi recreate`, `scripts/setup.py` |
| Diagnose | [diagnostics](../../../docs/diagnostics.md), `./pi doctor --summary` for runtime, `--operations` for scheduled checks, `--home-baseline` and `./pi review` for owner review |
| Add/change an optional service | [module contract](../../../docs/adding-a-service.md), `modules/<id>/compose.yaml` and `module.json` |
| Private routes or app enrollment | [access](../../../docs/access.md), `./pi access {plan,enroll,apply,remove,homer}`; route registration and application login are separate checks |
| Data recovery or image change | [recovery](../../../docs/recovery.md), [updates](../../../docs/updates.md), `./pi backup {snapshots,forget}`, `python3 -B scripts/check_images.py --write` |
| Actual host/client checks | [home security](../../../docs/home-security.md); keep observations in ignored private `local/` |
| Device profiles, guest boundaries or remote DNS | [network setup](../../../docs/network.md); identify the router model, keep DNS filtering distinct from traffic accounting and VPN egress |
| Home automation | [home module](../../../modules/home/README.md); Container, manual IP integration, exact observed proxy trust; hardware access requires a selected device |
| Personal folder sync | [files module](../../../modules/files/README.md); GUI access and sync transport are separate, preserve paired identity and recover independently of sync |
| Homer, monitors, schedules or capacity | [operations](../../../docs/operations.md) and [monitoring](../../../docs/monitoring.md). Keep timer examples opt-in and prove DNS fallback before scheduling pauses. |
| Browser namespace or legacy migration | [browser VPN](../../../docs/browser-vpn.md); Gluetun/Webtop form one lifecycle unit |

Read only the relevant runbook and source, then make the smallest complete change. Do not copy a service into a second Compose definition, add installer branches for modules, or make automatic monitor/portal generation a prerequisite for an unrelated fix. Preserve the distinction between DNS, private access and browser egress.

Keep the README approachable: explain the apps and link to the next task. Put owner-facing commands, configuration and migration details in the relevant docs; keep agent implementation guidance here. `setup.sh` and `pi` are thin dispatchers; `scripts/lib/config.py` owns checkout-relative paths, literal configuration, private writes and argv-safe Docker calls. Static validation uses dummy configuration, never an expanded production model.

## Deliver and leave a usable handoff

Use one PR for one concern. Create dependent layers only when they improve review; start new follow-ups from the verified target branch after the prior stack has merged. When editing an active stack, fix the owning layer and rebase its dependents using the available stack workflow. Do not rename an existing branch unless asked. Open or merge PRs within the user's requested scope; a new-PR request alone is not a request to merge it.

Run the applicable checks required by AGENTS.md. For documentation/skill-only work, validate the skill frontmatter and local links; avoid adding runtime tests for prose. For code or Compose changes, use the existing fixture tests and static validator. Use dummy inputs; a production restart is not a test. Report skipped prerequisites and what each check actually establishes.

For guide work run `python3 -B docs/guide/build.py --check` for offline source and export consistency. Follow the [authoring instructions](../../../docs/guide/README.md) for browser and print validation on a development machine. Keep generated exports with their sources.

Check CI for the exact PR head separately from local results. If a job cannot acquire a runner, record that infrastructure failure rather than calling it a code failure or a PASS; use a bounded retry when useful. Preserve an explicit user decision to merge with pending CI, let GitHub enforce required checks, and report the unresolved check state without bypassing repository rules.

Update `docs/TODO.md` when a remaining item changes. Keep historical delivery evidence separate from current live observations. A completion note should say what changed, the exact revision/PR, checks and limits, and the next action or missing input. Do not mark live gates complete from CI, synthetic fixtures or a container healthcheck. Keep raw/private evidence out of the PR and never rely on this workspace's `.context/` attachments being available to the next agent.
