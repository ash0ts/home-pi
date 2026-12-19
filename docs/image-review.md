# ARM64 image review, 19 December 2026

These are proposed pins in the [image lock](../config/images.lock.json).
No Pi was updated. The [scoped updater](updates.md) requires a reviewed
commit and a verified off-device snapshot before recreation. Keep each
service's previous image, source revision and matching snapshot together.
For rollback, [restore that data in isolation](recovery.md) before switching
versions. An older binary may damage a migrated database.

## Follow-up for the personal installation

The v2 [image lock](../config/images.lock.json) lists 20 services using
17 distinct image digests. The 19 December recheck matched the 16 images
in the original scan to their upstream tags. The additional [Chat
image](#before-updating) has ARM64 manifest evidence only.
New layer scans of the eight images used by the standard preset with Media
and Library reproduced **14 distinct Critical and 238 distinct High**
advisories, with no exact ID match in the 18 December CISA catalog. These
counts deduplicate across the selected images. Some packages have fixes
without a newer stable application image. Recheck the pinned builds before
use. Keep the optional administration, diagnostics and browser modules off
unless separately reviewed.

[Uptime Kuma 2.5.13](https://github.com/louislam/uptime-kuma/releases/tag/2.5.13)
ran its health check on ARM64 with an empty temporary database, no external
network, a read-only root filesystem, privilege escalation blocked and only
`NET_RAW` retained for ping. Test your restored database and monitors before
relying on alerts. This reduces access while upstream dependency findings
remain open.

## Before updating

The separate opt-in [Chat module](../modules/chat/README.md) adds a
[llama.cpp CPU server](https://github.com/ggml-org/llama.cpp/blob/0e66caddc718cfabf35b7c04c4097a8cfa26eb4e/.devops/cpu.Dockerfile)
at `server-b13449`. Its published manifest includes Linux ARM64. This image
was outside the earlier layer scans. Review its packages and test the
actual Pi's CPU, memory, local socket, isolation and restart before use.

| Services | Reviewed change | Check first |
| --- | --- | --- |
| Core | [Pi-hole](https://github.com/pi-hole/docker-pi-hole/releases/tag/2026.11.0) 2026.09.0 → 2026.11.0, [Tailscale](https://tailscale.com/changelog) v1.102.5 → v1.106.6, [Homer](https://github.com/homer-dashboard/homer/releases/tag/v26.12.2) v26.08.3 → v26.12.2 | Plan DNS continuity and independent local access. Update one core service at a time. |
| Health | [Uptime Kuma](https://github.com/louislam/uptime-kuma/releases/tag/2.5.13) 2.5.5 → 2.5.13-slim | The full build still includes Chromium flagged by CISA. Slim omits it. Check for Real Browser monitors that need bundled Chromium before switching. DNS, TCP, HTTP and Push checks do not require it. |
| Media and Anime | Rebuilt Debian images for [Python](https://github.com/docker-library/python/blob/152874b138f0b1c4699fbdcb52b174608cfbfff5/3.13/slim-trixie/Dockerfile) 3.13.18 and [nginx](https://github.com/nginx/docker-nginx/blob/0f97ccfcfb9b2c1947583e741d33ee2535953ffa/stable/debian/Dockerfile) 1.30.9 | Retest owner and player separation, direct playback and loss of the VPN tunnel. |
| Reading and files | [FreshRSS](https://github.com/FreshRSS/FreshRSS/releases/tag/1.31.0) 1.30.0 → 1.31.0, [Syncthing](https://github.com/syncthing/syncthing/releases/tag/v2.2.0) 2.1.5 → 2.2.0 | FreshRSS now submits the password directly. Use private HTTPS or an SSH tunnel. Update Syncthing peers for the folder separation fix. |
| Home | [Home Assistant](https://github.com/home-assistant/core/releases/tag/2026.12.2) 2026.9.4 → 2026.12.2 | Check integration changes in [October](https://www.home-assistant.io/blog/2026/10/07/release-202610/#backward-incompatible-changes), [November](https://www.home-assistant.io/blog/2026/11/04/release-202611/#backward-incompatible-changes) and [December](https://www.home-assistant.io/blog/2026/12/02/release-202612/#backward-incompatible-changes). |
| Browser and diagnostics | [Webtop Debian XFCE](https://docs.linuxserver.io/images/docker-webtop/) ls215 → ls227, [Speedtest Tracker](https://github.com/linuxserver/docker-speedtest-tracker/releases/tag/v1.15.3-ls187) v1.15.0-ls174 → v1.15.3-ls187, [Netdata](https://github.com/netdata/netdata/releases/tag/v2.13.1) v2.12.0 → v2.13.1 | Preserve the browser profile and Speedtest application key. Review Netdata's host access before enabling. |
| Administration | [Portainer CE](https://github.com/portainer/portainer/releases/tag/2.45.6) 2.45.1 → 2.45.6, [Dozzle](https://github.com/amir20/dozzle/releases/tag/v11.6.3) v11.2.0 → v11.6.3 | Leave unused services disabled. Both have access to the Docker daemon. |

## What the scan established

Trivy 0.72.0 with its 18 December database scanned the Linux ARM64 child
of each of 16 distinct images. Each scanned configuration digest matched
its child manifest. The [CISA catalog](https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json)
dated 18 December matched no core, health, Media or Anime package. Its
only remaining match was [CVE-2026-123158](https://security-tracker.debian.org/tracker/CVE-2026-123158)
on Webtop and Home Assistant. That advisory requires an SSH server. Both
inventories showed client tools and no OpenSSH server package.

Counting each advisory once per image and severity yielded **29 Critical
and 673 High** matches. A package fix was listed for 14 and 380 respectively.
Those numbers include repeated IDs across images and do not establish
runtime exposure. Recheck upstream builds before deployment, particularly
Kuma's dependencies, FreshRSS's Apache packages and Home Assistant's media
libraries.

[TorrServer MatriX.152](https://github.com/YouROK/TorrServer/releases/tag/MatriX.152)
and [Gluetun v3.41.3](https://github.com/qdm12/gluetun/releases/tag/v3.41.3)
remain pinned pending newer stable builds. Gluetun still has High matches.
TorrServer contains [affected FFmpeg packages](https://security-tracker.debian.org/tracker/CVE-2026-135736).
Inspection of its four verified ARM64 layers found the two helpers at
`/usr/bin/ffmpeg` and `/usr/bin/ffprobe`. The Go server is a static ELF
without a dynamic interpreter or shared-library dependencies. The media
module masks both executables for direct playback. This limits access and
leaves the packages unpatched. Debian classifies the gateway's
[libxml2 match](https://security-tracker.debian.org/tracker/CVE-2026-6653)
as minor. No live runtime or network protections were tested by this scan.
