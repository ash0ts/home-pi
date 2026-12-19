# Home Pi

Keep using your usual Wi-Fi. Your router connects the house to the internet.
The Pi gives you a private home page, filtering for the devices you choose
and a way to reach your apps when you're away.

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

Add other apps when you need them: **FreshRSS** for following blogs and news, a **Webtop browser with its own VPN**, or tools for speed tests, system stats and container management. These extras stay off until you choose them.

Want to make the house more useful? Add [Home Assistant](modules/home/README.md)
for a simple automation, or [Syncthing](modules/files/README.md) to keep selected
personal folders in sync. Both stay off until selected.

Ad filtering, remote access and the browser VPN each do a different job. The browser VPN applies to that browser; it doesn’t put your whole home behind a VPN.

**One phone bookmark.** The optional [owner Library](modules/anime/README.md#one-bookmark)
has **Watch** for tonight’s picks, **Read** for comics and research notes,
and **Home** for shopping, records and routines. [Pack a PDF for a flight](docs/phone-setup.md#read-on-the-go)
or add [private Chat](modules/chat/README.md) on the same bookmark. It uses
the existing Media owner login. The projector keeps its separate playback login.

## Start here

- **Old card or no personal computer?** [Check from your phone first](docs/phone-setup.md). Preserve the original microSD. Use the Pi itself to prepare a separate spare with the [v2 phone kit and checksum](https://github.com/ash0ts/home-pi/releases/tag/phone-kit-v2).
- **New Pi and a Mac?** Follow [first boot and guided setup](docs/personal-setup.md#1-connect-the-pi). With the matching media bundle, double-click **Set up Home Pi.command** in Finder. The guide checks the Pi, offers installation and walks you through sign-in. Reopen it to resume.
- **Watching on a projector?** Keep the Pi by the router. Choose a release in [Library](modules/anime/README.md) on your phone, then play it in Kodi over Wi-Fi. The optional [media module](modules/media/README.md) uses a separate Mullvad device.
- **Exploring?** Run `./pi modules --catalog` from the checkout to see the options before setup.
- **Pi not set up yet?** Start with [first boot](docs/setup.md#if-your-pi-is-not-set-up-yet), then get the core apps running.
- **Already running Home Pi?** Start with [existing installations](docs/setup.md#existing-installations) to keep your settings and data.
- **Checking a running Pi?** Run `./pi doctor --summary` on the Pi for the next action. Use the [remaining-work checklist](docs/TODO.md) to pick up an unfinished task.

The code and automated checks are in place. Checks on the actual Pi and home network are still pending; [delivery notes](docs/implementation-status.md) record what has been tested.

## Find what you need

| I want to… | Guide |
| --- | --- |
| Find a show on my phone and watch on the projector | [Personal setup](docs/personal-setup.md) · [Library](modules/anime/README.md) · [Kodi playback](modules/media/README.md) |
| Open my apps privately | [Access and sign-in](docs/access.md) |
| See what’s working or troubleshoot a problem | [Diagnostics](docs/diagnostics.md) |
| Recover from a lost phone, failed disk or outage | [Get back in](docs/recovery.md#when-a-phone-or-the-pi-is-lost) · [Backup and recovery](docs/recovery.md) |
| Update the apps | [Reviewed updates](docs/updates.md) |
| Know when something breaks | [Everyday operations](docs/operations.md) · [Independent outage alerts](docs/monitoring.md) |
| Schedule backups after a successful restore | [Backup schedule and DNS continuity](docs/operations.md#schedule-only-after-a-recovery-drill) |
| Find a manual or warranty | [Household handbook](docs/household.md#find-a-manual-when-the-internet-is-out) |
| Organize devices, guest Wi-Fi and DNS filtering at home or away | [Start with your network](docs/network.md) |
| Try a home automation or sync a personal folder | [Home Assistant](modules/home/README.md) · [Syncthing](modules/files/README.md) |
| Try the feed reader or private browser | [Reading](modules/reading/README.md) · [Browser](modules/browser/README.md) |

Working on the repository? Start with the [agent skill](.agents/skills/home-pi/SKILL.md) and [contributor rules](AGENTS.md). The [module guide](docs/adding-a-service.md) explains how to add a service.
