# Home Pi

Connect the Pi to the router by Ethernet. Use your phone to open private
apps, pick a show or take a comic offline. The projector plays over Wi-Fi.
Your router still runs the network, and you choose which devices use Pi-hole.

## Start here

| Your situation | First step |
| --- | --- |
| **Personal phone and a spare drive** | [Check the original card, then set up the spare](docs/phone-setup.md). No laptop needed. |
| **Home Pi already installed** | [Identify and back up the installation](docs/setup.md#existing-installations). For an older kit, follow [phone kit updates](docs/updates.md#from-a-phone-kit). |
| **Fresh Pi with a personal computer** | [Prepare the Pi and choose a guide](docs/setup.md#guided-first-installation). The Mac launcher requires a separate matching bundle. |
| **Already set up** | Run `./pi access bookmarks` in the Pi checkout for verified links or `./pi doctor --summary` for the next action. |

The [public v3 kit and checksum](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v3)
are for a fresh spare or resuming that exact build. Keep the original card intact.
The [delivery notes](docs/implementation-status.md) distinguish automated checks
from tests still needed on your equipment.

## Household guide

**[Illustrated guide](docs/guide/README.md)** · [Print edition](docs/guide/household.pdf) · [Household setup](docs/household.md) · [Guest card](docs/household/guest-card.html) · [Troubleshooting](docs/diagnostics.md#start-with-the-symptom)

[![An example living room. A cable connects the Pi to the router. The phone stays on home Wi-Fi and the lamp keeps its manual switch.](docs/guide/art/home-1.svg)](docs/guide/README.md)

Open [the interactive guide](docs/guide/index.html) locally to compare two
views of each task. **Technical notes** explains the settings and links to the
files behind the drawing. Save the PDF to your phone and open **page 7** with
Wi-Fi and mobile data off. The [Home help card](docs/household.md#put-everyday-actions-first)
gives everyone a place to find that copy while the Pi is online.

## What you get

New installations start with four services:

| App | What it does |
| --- | --- |
| **Pi-hole** | Helps block ads and trackers on devices set up to use it. |
| **Tailscale** | Gives you private remote access to your Pi. |
| **Homer** | Puts links to your apps on a simple home page. |
| **Uptime Kuma** | Checks whether the services you choose are up. |

**One phone bookmark for personal use.** Add [Media](modules/media/README.md)
for the owner queue and the projector's separate playback login, then
[Library](modules/anime/README.md#one-bookmark) for **Watch**, **Read** and
your private **Home** list. Optional [Chat](modules/chat/README.md) shares
the Library login. Keep these owner links off the household Homer page.

Browse the other optional apps with `./pi modules --catalog`. The
[browser VPN](docs/browser-vpn.md) and Media each use their own tunnel.
Neither routes the whole household through a VPN.

## Find what you need

| I want to… | Guide |
| --- | --- |
| Find a show on my phone and watch on the projector | [Phone setup](docs/phone-setup.md#set-up-the-spare-from-the-phone) · [Library](modules/anime/README.md) · [Kodi playback](modules/media/README.md) |
| Read comics on a flight | [Save a local PDF and resume later](docs/phone-setup.md#read-on-the-go) |
| Talk to the optional model | [Add Chat on the existing private connection](docs/phone-setup.md#talk-to-your-pi) |
| Open my apps privately | [Access and sign-in](docs/access.md) |
| See what’s working or troubleshoot a problem | [Diagnostics](docs/diagnostics.md) |
| Recover from a lost phone, failed disk or outage | [Get back in](docs/recovery.md#when-a-phone-or-the-pi-is-lost) · [Backup and recovery](docs/recovery.md) |
| Update the apps | [Reviewed updates](docs/updates.md) |
| Know when something breaks | [Everyday operations](docs/operations.md) · [Independent outage alerts](docs/monitoring.md) |
| Schedule backups after a successful restore | [Backup schedule and DNS continuity](docs/operations.md#schedule-only-after-a-recovery-drill) |
| Find a manual or warranty | [Household handbook](docs/household.md#find-a-manual-when-the-internet-is-out) |
| Organize devices, guest Wi-Fi and DNS filtering at home or away | [Start with your network](docs/network.md) |
| Try a home automation or sync a personal folder | [Home Assistant](modules/home/README.md) · [Syncthing](modules/files/README.md) |
| Try the feed reader or private browser | [FreshRSS](modules/reading/README.md) · [Browser](modules/browser/README.md) |

Working on the repository? Check [remaining work](docs/TODO.md), the [agent skill](.agents/skills/home-pi/SKILL.md) and [contributor rules](AGENTS.md). The [module guide](docs/adding-a-service.md) explains how to add a service.
