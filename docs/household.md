# Everyday use at home

Start with the [illustrated guide](guide/README.md) or keep the
[print edition](guide/household.pdf) on a phone. The examples show what to
look for once the owner has set things up. The guide cannot control the house.

Make one task easy enough to do from a phone with one hand. Keep a paper
alternative for anything you need during an outage. You can prepare the guest
card and handbook before the Pi exists.

**Which Home?** The shared **Home** bookmark opens Homer on port 443 for
help and household links. **Library → Home** on 8455 holds the owner's
[private list](../modules/anime/README.md#one-bookmark). Keep Library,
Media queue and admin addresses in your personal bookmarks. No one needs
the owner password to use Homer.

Copy these examples before filling them in. Keep household details and filled
copies out of Git. Nothing here enables a service, grants access, pairs a
device or sends a message. Before using an app, complete the
[core and recovery steps](TODO.md#ordered-checklist) and [private sign-in](access.md).

## Put everyday actions first

**Start with help that works during an outage.** Open the [print edition](guide/household.pdf)
on your phone, save it to local storage as **Home help**, then open page 7
from the saved file with Wi-Fi and mobile data off. Try it on a second device.
If a site stops loading, compare the two devices. Keep the printed
[help sheet](household/offline-help.md) nearby for private contacts.

First startup seeds an empty `homer/assets` directory with
`config.yml`, `home-help.pdf` and `guide.html`. Download the PDF while
connected. If an existing Homer setup lacks the PDF, back up
`homer/assets` and copy only the generic
[household PDF](guide/household.pdf) to `homer/assets/home-help.pdf` on the Pi.
Never put a filled help sheet or guest code there.

1. **On the phone**, save the verified private Homer address as **Home**.
   If a second personal device has a grant for 443, bookmark the same page
   there. Aim for one tap to open Home and
   another to reach a task after signing in. Pin a frequently used Home Assistant
   view directly if you want the second tap to operate a light.
2. If **Sites won’t open** is missing, merge just that card from the
   [Homer example](household/homer.example.yml) into the existing
   `homer/assets/config.yml`. Open it on an authorized device.
   Some viewers open the first page. Go to page 7 for Wi-Fi help.
   Save a copy before relying on it, since Home itself needs a connection.
   For optional cards, replace each placeholder with the **tested** private URL
   from [operations](operations.md#keep-homer-useful) before uncommenting.
   Use one column, large cards and short names. Check labels at your usual text size.
   For example, **Reading** opens [FreshRSS articles](../modules/reading/README.md).
   For offline comics, use **Library → Read** on your phone.
3. **Keep administration in the owner's private bookmarks.** Include DNS,
   monitoring and **Sync settings** there. Homer serves its
   [configuration](https://github.com/homer-dashboard/homer/blob/main/docs/customservices.md)
   to its viewers. Keep keys, private files and account links containing tokens
   out of it. A hidden link or dashboard card grants no protection. Check the
   actual permissions and app logins by opening each URL directly from allowed
   and denied clients.
4. **Check stale pages.** Homer can display a [cached page](https://github.com/homer-dashboard/homer/blob/main/docs/configuration.md).
   Its connection warning concerns the dashboard. Check the app and device
   separately. If the page is disconnected, the expected report is overdue or
   the control does not respond, use the physical switch and check locally.
   After removing an app, remove its link and monitor, reload both devices and
   confirm the old address no longer works.

## Hand a guest one card

![Match the sample name Visitors on the card and phone before joining. The illustrated code cannot connect a device.](guide/art/guests-1.svg)

First verify [guest isolation](network.md#guests-and-smart-devices) on the
actual router. Keep guests off the primary network and the private dashboard.

1. Open the [guest card](household/guest-card.html) locally in a browser.
   Enter the exact **guest** network name and guest password. The page
   generates the code locally. If you already have a guest code, leave
   the password blank and attach it on paper or choose a PNG/JPEG file.
   The page cannot check which network an uploaded image joins.
2. Choose **Print card** on a trusted printer with headers and footers off,
   then click **Clear**. Keep the card and any saved image as private as
   the password. Clear does not delete source images or print jobs. Keep
   copies out of Git, Homer and the handbook. Replace them after a password change.
3. Test the printed code on a personal device without private VPN access or
   a mobile data connection. Check the joined network, internet access and denial of
   primary devices and Pi administration. If isolation fails, withdraw the card.

## Find a manual when the internet is out

![The laptop opens the dishwasher manual with Wi-Fi off. A synced Pi and a separate backup hold other copies.](guide/art/files-2.svg)

Use one private folder on a personal laptop for the household handbook.
Fill in the [offline help sheet](household/offline-help.md), print it for
residents and keep a local copy on a locked phone. Confirm it opens with
Wi-Fi and mobile data off. Keep passwords and recovery codes elsewhere.

- Make one folder per room, then one per appliance, for example
  `Home/Kitchen/Dishwasher/`. Keep the [appliance record](household/handbook.md),
  manual, receipt, warranty and dated service notes together. Restrict access
  to personal paperwork.
- In your existing private calendar, add the next maintenance task from the
  manual and a review before the warranty expires. Include who will do it
  and the folder name. After each job record the date and set the next reminder.
  This routine needs no calendar access from the Pi.
- For an optional Pi copy, [pair one folder](../modules/files/README.md#pair-one-computer-and-folder).
  Start with a harmless manual. Recover a deleted test copy from an independent
  backup before including private documents. Open files in the local file
  manager. Sync settings opens an administration screen.

## Try one useful automation

![The lamp is on. The owner taps the off control once and keeps the physical switch available.](guide/art/lamp-1.svg)

Choose **one** compatible local device using the
[Home Assistant module](../modules/home/README.md#add-the-first-device).
Try a lamp first if one is available. Keep existing alarms and manual controls in
service. Verify the device's real state, reporting interval and units first.
Replace every sample entity ID and review the target before saving a rule or card.

| Task | In Home Assistant | If the Pi or device is offline |
| --- | --- | --- |
| Bedtime | Offer one button to turn off a chosen lamp. | Use its physical switch. |
| Low battery | On the device's low-battery signal, add a reminder for the correct replacement. | Follow the manual's inspection schedule. |
| Unusual temperature | Flag a sustained reading outside the room's chosen range. Check a second reading before acting. | Read a local thermometer and use the normal manual controls. |
| Leak | Flag a wet reading immediately. Check the location and confirm dry locally before dismissing. | Use the independent alarm and the handbook contacts. |

For a lamp, add the [bedtime card](household/bedtime.example.yaml)
in a new dashboard's manual card editor. Exit edit mode to test
[visibility](https://www.home-assistant.io/dashboards/conditional/). The
[tile](https://www.home-assistant.io/dashboards/tile/) shows state and last
update. The off button appears only when the lamp reports on. An unchanged
value can be old even on a working light. Never assume a timestamp proves the
device is reachable.

For a leak sensor, adapt the [example automation](household/leak.example.yaml)
in a new automation's [Edit in YAML](https://www.home-assistant.io/docs/automation/yaml/)
view. Confirm that `on` means wet. It creates a
[notice inside Home Assistant](https://www.home-assistant.io/integrations/persistent_notification/).
Phone delivery needs a separately approved destination and a real receipt test.
Check the sensor on first setup too, since an already wet sensor may have no new
[state change](https://www.home-assistant.io/docs/automation/trigger/).

**Before relying on it**, try the manufacturer's safe test procedure or operate
the selected lamp. Verify the result in the room, test the manual fallback,
check unknown or unavailable states, then check reconnect and app restart.
Keep automated changes to locks, heat, water and other critical equipment out
of this trial. Disable the rule or remove the card if it misbehaves. Record
dated results privately in ignored `local/` and complete the module's
[live checks](../modules/home/README.md#live-acceptance) only when observed.
