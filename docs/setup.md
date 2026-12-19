# Setup and migration

**Reuse an existing installation?** Start with [inventory and backup](#existing-installations).
If you are unsure what is on the microSD, [check it first](phone-setup.md#check-first).
Use the installation steps below only on a fresh destination.

## Guided first installation

Choose one path. The guide handles the standard four services and offers
Media and Library separately. Confirm each stage and keep router DNS unchanged.

- **Personal phone and Ethernet.** Follow [phone setup](phone-setup.md).
  It covers first boot on a spare, transfer, sign-in and temporary admin
  links. For a verified Pi checkout, preview with `./pi guide --from-phone --dry-run`.
- **Personal Mac and phone.** Follow the [one-owner guide](personal-setup.md#1-connect-the-pi).
  The launcher needs its own matching private bundle. With a clean public
  checkout on the Pi, run `./pi guide` and open the [Mac tunnels](access.md#https-registration)
  when prompted. This path offers Mac-only admin routes.

Resume the same guide after a pause. If a service stopped, the selected
apps differ or versions have changed, [check the existing installation](#existing-installations)
before proceeding.

## Manual first installation

For a custom selection or manual installation, follow [first boot](#if-your-pi-is-not-set-up-yet),
check [requirements](#requirements), then run the [installation steps](#new-installations)
once. Finish [enrollment and readiness](#if-services-start-but-the-checks-are-incomplete)
after the services start. Skip this path if you used the guide.

## If your Pi is not set up yet

For a new Pi with blank boot media, use [Raspberry Pi's first-boot guide](https://www.raspberrypi.com/documentation/computers/getting-started.html)
and Raspberry Pi Imager. Choose a supported **64-bit Raspberry Pi OS Lite** for
your actual hardware. Set your own hostname and login, enable SSH with your
chosen authentication, and connect the Pi to the router by Ethernet where
available. Keep credentials private; there is no assumed default `pi` login.
Do not reimage an existing installation to follow this guide.

Find its address in the router's connected-device list and connect from your own
computer with `ssh USER@ADDRESS`, replacing both with your actual values. Keep a
console or second working management connection available. Verify `uname -m`
reports `aarch64`, and record hardware, storage and router details privately.
If Git is missing, install it explicitly from the OS repositories before cloning
(`sudo apt update`, then `sudo apt install git` on Raspberry Pi OS).

Continue with the requirements and new-install steps below. Get the core apps
working before changing household DNS or selecting Home Assistant/Syncthing.

## Requirements

Deploy on a supported 64-bit ARM Linux host using a normal account that owns the checkout. Startup needs Python 3.9+, Bash, Docker Engine 28.0.0+ with Compose 2.24.0+, curl, openssl, iproute2 and [dig](https://packages.debian.org/trixie/bind9-dnsutils). Static validation also needs ShellCheck. A workstation can generate configuration and run static tests without starting containers.

Check the **server** version. Older Docker releases can expose
[localhost publications to other devices on the same link](https://docs.docker.com/engine/network/port-publishing/).
Startup, enabling new services, reviewed app updates and publishing routes check
both versions. Read-only checks and route removal remain available. For an older
installation, inventory and back up the existing deployment before planning an
Engine upgrade. No command here upgrades Docker automatically.

`./pi install-deps` installs base tools including `bind9-dnsutils`, `restic`
and `shellcheck` on Debian-family ARM64 systems. By default it expects Docker
and Compose to be installed already.

On a **fresh ARM64 Bookworm or Trixie** host without Docker, the guide can
offer `./pi install-deps --with-docker` before configuration. This checks
the Docker signing key against a reviewed hash, adds Docker's signed Debian
APT source and installs Engine, Compose and related packages with sudo.
The daemon may start and change host networking. Existing Docker state or
a conflicting source stops this path. Use [Docker's Debian instructions](https://docs.docker.com/engine/install/debian/)
for manual installation. Neither path starts Home Pi or enrolls Tailscale.

Keep the checkout and configuration under your regular account. If Docker
requires sudo, authenticate in the **current terminal** with `sudo -v` and
use `export PI_DOCKER_SUDO=1` in that session. The wrapper uses `sudo -n`
for Docker, so renew authorization if it expires. The guide's own choice
doesn't carry into a new SSH session. Docker-group access also grants broad
host privileges. Never change Docker socket permissions or run `sudo ./pi`.

Run managed operations on the actual Docker host. Verify the active
[Docker context](https://docs.docker.com/engine/manage-resources/contexts/)
with the same account and privileges used by the checkout. Commands inspect
the saved endpoint and pin the local Unix socket throughout each run. A
remote endpoint or named `DOCKER_CONTEXT` override stops the command before
contacting that daemon. Keep target overrides out of the checkout's `.env`.
Verify local storage, port ownership and project labels on that same host.

## New installations

On a fresh Pi, run commands one at a time and stop if one fails. Use a
clean checkout of a revision you have reviewed.
If `~/home-pi` exists, identify it first. If already in the right checkout,
skip the clone. Check the printed commit before running project code.

```sh
cd "$HOME"
git clone https://github.com/ash0ts/home-pi.git home-pi
cd home-pi
git rev-parse HEAD
git status --porcelain --untracked-files=all
```

Stop on an error or any status output. Run `./pi install-deps` for an
existing Docker installation. On a [supported fresh host](#requirements)
without Docker, use `./pi install-deps --with-docker` instead.

**Choose the initial services before configuring.** The default is Pi-hole,
Tailscale, Homer and Uptime Kuma. For just the first three run
`./pi init --preset core` first. A preset cannot replace an existing selection.

```sh
./pi configure --project-name home-pi --dry-run
./pi configure --project-name home-pi
./pi validate
```

Manual configuration generates the Pi-hole password. Open `.env` privately
and save that password in your password manager. The interactive guide asks
you to choose it instead. `./pi validate` checks the repository with dummy settings.
`./pi start` checks the actual selection and host before starting.

Ordinary commands require a regular `.env` file owned by the checkout
account, with mode 0600 and no symbolic or hard links. If only its mode
changed, first verify the file and account privately. Run `./pi configure --dry-run` to review missing settings, then `./pi configure` as the owner to
repair permissions. A link or wrong owner requires manual recovery. If others
could have read the file, review the affected logins separately.

Configuration detects the host timezone when available and writes private `.env` credentials atomically with mode 0600, including a valid initial Speedtest encryption key. Repeating it preserves existing valid settings and secrets. Edit the file privately; do not paste its contents into terminals, issues or chats. Single-quote values containing a literal `$`. The empty credentials in `.env.example` are documentation, not replacements for generated or existing credentials.

Before starting on the Pi, complete the [home-network inventory and recovery preparation](home-security.md) and review [private access](access.md). Fetch the reviewed images, then start the selected services:

```sh
./pi pull
./pi start
```

Use `./pi start` only for a new installation. It checks the platform, dependencies,
Docker, free space, TUN device and listeners. It refuses existing project
containers, even stopped ones. If Docker lost its containers, deployment or
recovery records, an existing named volume or data in a selected service's
writable directories also stop startup before it stages files or starts an
image. A fresh configuration, empty directories and unmodified copies of the
three supplied Homer files are safe to reuse.

On a blank installation, startup seeds `homer/assets` with the offline home page
and troubleshooting guide, starts local images, records the clean deployment
commit for future updates and checks readiness. Each setup stage supports
`--dry-run` without external commands or writes. For settings passed into
a running container, use [reviewed recreation](updates.md#choose-an-update-scope)
with unchanged image pins. Doctor reads DNS probe settings on each check.
Changing those alone requires no service restart or recreation.

### If services start but the checks are incomplete

The installer cannot choose your resolver or enroll your account. Leave household
DNS unchanged. A nonzero exit after **Services started** can mean these steps
are still pending. Check any actual failures in the summary first.

1. Complete [private enrollment](access.md#https-registration). Use a temporary
   SSH tunnel to reach Pi-hole's loopback admin page on port 8081 at `/admin/`.
   If you selected Kuma, create its admin account through the tunnel on
   3001 before recording enrollment. Review the device policy and publish
   only the intended routes, starting with Home on 443.
2. Select a harmless test name you control, block it for the probe client and
   set the [probe values](diagnostics.md#functional-dns-probes) privately. Keep
   the permitted test name separate. Doctor reads these settings each run.
3. Run `./pi doctor --summary` again. Standard readiness can pass while
   backups, remote client tests and household checks are incomplete. Complete
   a [restore drill](recovery.md#prove-application-recovery-and-prepare-cutover)
   before using the Pi for client DNS or enabling extras.

## Existing installations

If Docker shows no containers but startup found retained data, leave the data
and private records in place. Verify the original Docker host, project name
and storage mounts. If you lost the containers, use the [recovery
guide](recovery.md) to verify a matching backup, revision and image in
isolation. Deleting markers or changing the project name can hide the only
evidence of the installed version.

If the private configuration was lost, recover it from an independent copy
before configuring. Existing application data or deployment records can block
fresh initialization even when a disk is absent. Verify the correct mounts
before retrying. If Speedtest has been installed, recover its exact original
key before proceeding. Keep existing secrets and data in place.

These steps use the commands in this reviewed version. If the old checkout
lacks `./pi`, leave its installer alone. Preserve the original checkout,
configuration and data, then follow [recovery](recovery.md) before introducing
new code at that location.

1. **Inventory before changing configuration.** Find the installed project name in a container's `com.docker.compose.project` label, then run `./pi inventory --project INSTALLED_NAME`. Keep the report private. Verify enabled services, bind paths, named volumes, ownership and actual image IDs/digests. A new project name can select empty replacement volumes.
2. **Retain a recoverable copy.** Preserve `.env`, all service data and configuration, previous images and the source revision. Follow [recovery](recovery.md) before any migration, including arranging DNS continuity when Pi-hole must pause. Keep independent management access and preserve the Tailscale state directory.
3. **Configure in the original checkout location.** Run `./pi configure --project-name INSTALLED_NAME`. Existing valid bytes are retained and missing settings appended; changing the recorded project name is refused. If an existing Speedtest key is invalid, stop that service deliberately, retain its database/configuration and follow [Speedtest's encryption migration guidance](https://docs.speedtest-tracker.dev/security/encryption). Never generate a replacement key over encrypted data.
4. **Import the installed selection.** Run `./pi init --existing` after inventory and private configuration. It requires all three core containers, rejects duplicates and unknown or partial groups, and compares any saved selection against the inventory. This includes stopped containers. A mismatch preserves the saved selection. Check deliberately disabled modules and the last known configuration before reconciling. An existing Webtop installation without Gluetun needs the explicit [browser migration](browser-vpn.md#maintenance).
5. **Apply one reviewed scope at a time.** Use [updates](updates.md), including explicit retirement of the existing Watchtower container. Environment changes require Compose recreation; `restart` alone does not apply them. A rollback after a database migration needs the previous image and matching restored data. Do not use `down -v` or broad pruning to troubleshoot.

If Pi access is unavailable, keep migration pending. An inventory from an unrelated workstation cannot establish the installed project's identity or storage.

### Recover a stopped service or interrupted first startup

Use the private inventory and `./pi doctor --services SERVICE` first. If a
backup was interrupted, follow [writer recovery](recovery.md#recover-an-interrupted-backup).
For an intentionally disabled app, follow [re-enable checks](access.md#return-a-disabled-app-to-service).

For an already selected container, confirm its exact project, image, mounts,
ownership, credentials and reason for stopping. Preserve its data and verify
the original local daemon and access policy. With permission to bring it
back, use `docker start EXACT_CONTAINER_ID` for that verified container only.
Check scoped doctor and a client before changing anything else. A changed
image or database needs the [reviewed update](updates.md) or recovery path.

If a first startup created only part of a project, leave working services
alone. Inspect the missing service's error privately. Verify its original
selection, pinned image, dependencies and empty or recovered storage before
creating anything. Use the reviewed file list from `./pi plan` with
`up -d --no-deps --no-recreate --pull never SERVICE` only for a confirmed
missing service on a new installation, with dependencies already ready.
Keep household DNS unchanged until the full acceptance checks pass.

## Service configuration notes

- **Pi-hole:** v6 uses `FTLCONF_dns_upstreams`. Values supplied through `FTLCONF_*` are controlled by configuration rather than its UI. Review existing `pihole/etc-dnsmasq.d` files and set `PIHOLE_CUSTOM_DNSMASQ=true` only when they must remain effective. Doctor compares effective upstreams and tests declared TCP/UDP DNS and a controlled block fixture. See [Pi-hole's environment settings](https://docs.pi-hole.net/docker/configuration/) and [DNS diagnostics](diagnostics.md#functional-dns-probes).
- **Tailscale:** retain state and enroll once through an interactive session or short-lived key. `TS_AUTH_ONCE=true` reuses enrollment; route acceptance, exit nodes and subnet advertisements are not enabled. The container does not automatically configure SSH into the host. See [private access](access.md) for enrollment and HTTPS routes.
- **Speedtest and Webtop:** config-directory ownership must match PUID/PGID before recreation. Preserve existing application keys, account settings and data paths.
- **External storage:** declare the expected mounted filesystem in private `local/storage.json` before enabling a dependent module. Directory existence alone does not prove that the disk is mounted; see the [module guide](adding-a-service.md).

## Choosing optional apps

`./pi modules --catalog` lists module IDs, descriptions, dependencies and guide paths
without reading private state, invoking Docker or writing files. Use `./pi modules`
after setup to include the current selection. `./pi help COMMAND` shows syntax.
The optional [Library](../modules/anime/README.md) uses ID `anime` and depends on
`media`. Review its requirements before enabling it.

On a **core-only** installation you can add Kuma with the `health` module.
Skip this example if you chose the standard installation.

```sh
./pi plan --enable health
./pi pull health
./pi enable health
```

`./pi disable health` stops its services and removes owned routes while preserving data. Optional-module changes leave core DNS and remote access running. Complete each app's first-run login and native monitor setup separately.

Managed commands include only the selected Compose fragments. Raw `docker compose` against the root file includes core services only. Image downloads do not change running containers; use the update workflow for an existing deployment.

For ongoing use, follow [operations](operations.md), [access](access.md), [diagnostics](diagnostics.md) and [recovery](recovery.md). Tests and healthchecks establish their stated scope; actual client access, network policy and restores still need deployment evidence.

For device profiles, guest boundaries and optional filtering while away, follow
[network setup](network.md). It includes staged client tests and rollback;
changing DNS and enabling an optional app are separate operations.
