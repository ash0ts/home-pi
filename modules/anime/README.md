# Home Pi Library

Use one private bookmark on your phone for **Watch**, **Read**, **Home**
and optional [Chat](../chat/README.md). The module name in Pi commands is
`anime`. [Set it up](#turn-it-on) after testing Media and Kodi.

| I want to… | Start here |
| --- | --- |
| Find a new episode | [Watch → Discover → Anime → + Follow](#try-one-episode) |
| Track movies or TV | [Save a title, then Watchlist → Automatic releases](#movies-and-tv-shows) |
| Read on a flight | [Read → Import comic → Save on Pi](#reading-on-a-phone), then **Save offline** |
| Save a chapter link or research note | **Read → + Add** |
| Remember a warranty date | **Home → Shortcuts → Warranty reminder** |

Automatic checks suggest releases. You choose each one with **Send to queue**.
Choose releases you have permission to share. BitTorrent can upload too.

## One bookmark

Connect Tailscale, open **Library** from `./pi access bookmarks` and sign
in as **owner**. Pin the verified HTTPS address ending in `:8455/` for
Watch or `:8455/#read` for Read. An old **Anime** bookmark ending in
`:8455/` still works. Replace an old `/anime/` path. If tabs are missing
after a reload, check the [installed release](../../docs/release-snapshots.md).

Anyone with this address, network access and the owner login has access to
every tab. **Home** inside Library is private. Keep the shared Homer page
on **443** free of personal links and titles. Give the projector only
the player login on **8454**.

- **Watch → Tonight** shows one entry per title. A saved place comes first,
  then a previous send, then matches to review or holds. In **History**,
  tap **Mark watched** when you finish. **Check queue entry** checks for
  a previous send without opening the file or resending it. A listed hash
  can still be waiting for peers. Confirm playback in Kodi.
- **Read → + Add** saves a manga, manhwa, paper, article or talk. Give it
  a title and a place like “Chapter 28.5 · page 4”. Optional public HTTPS
  links open on your phone. Remove tracking, fragments and sign-in details.
  Saving a link makes no publisher request. Keep editions separate. Watching an
  adaptation or opening a feed item never moves the chapter bookmark.
- **Home → + Add** saves a task, shopping item, household record or routine.
  **Shortcuts** offers editable Wind down and Warranty reminder examples.
  Try saving a manual location and warranty date. Tap the title and **Save
  calendar file** to import the title and date into a personal calendar.
  The file has no alarm or notes. Set reminders in the calendar and update
  them there if the date changes. A routine is a reusable note. Real lights
  still need a [configured automation](../../docs/household.md#try-one-useful-automation).
  Keep the [guest QR card](../../docs/household.md#hand-a-guest-one-card) offline.

Tap a saved item to see its notes, edit it or move it to Finished or Done.
Search filters the current view on your device. In Reading and Comics it
includes imported book titles. **Summarize notes** extracts
up to two sentences from that one Read entry. On a compatible browser you
can separately opt into its [built-in AI](https://developer.chrome.com/docs/ai/summarizer-api).
Library checks for an already available model. Check the result against
the source. No summary is saved. No model server or external AI account
is required.

**Shortcuts** offers publisher links and optional Pi services. Verify each
Pi address against `./pi access bookmarks` first. For chapter updates, save a
public WEBTOON series list link ending in `/list?title_no=…` as **Manga**
or **Manhwa**. Tap the saved title and **Check chapters** to request recent
titles through the Media VPN.
The publisher sees the requested series. Results can be ten minutes old.
Episode links open on your device. A title can include spoilers. Saving a
place remains a separate choice.

For periodic checks, under **Read → Shortcuts → Choose feeds for FreshRSS**,
select unfinished WEBTOON series or arXiv subjects. Tap **Save OPML file**
and import it through [FreshRSS](../reading/README.md). It contains selected public feed addresses
and labels only. Keep it private. FreshRSS requests those feeds directly
from publishers, independently of the Media VPN. A feed can be empty,
unavailable or point to a chapter that requires a separate publisher login.
An episode link is a bookmark. A publisher's in-app downloads and account
unlocks stay with that publisher.

Read and Home use the same Library deployment and login as Watch. They
remain usable during a feed outage while Library is running. Stopping
Library takes all tabs and the Chat interface offline. Keep essential information and
recovery instructions available separately.

## Reading on a phone

1. Get an unencrypted CBZ or ZIP of page images you have permission to keep.
   A creator may offer both paged and vertical versions, as in
   [ARENOPIA #1](https://arenopia.itch.io/noan-01). Save the file to your device.
2. Open **Read** in the **Reading** or **Comics** view. Choose **Import
   comic**, pick the file and confirm the title and direction. Choose
   **Vertical scroll** for manhwa strips. Tap **Save on Pi**.
   If the connection drops, check the shelf before retrying. A duplicate
   file is rejected.
3. Tap a book title. Swipe between pages, use arrow keys or scroll. The
   page menu jumps directly to a page. **Saved on Pi** means you can reopen
   it from another approved device. An open tab with an older version
   cannot overwrite a newer saved position. Note the page, then reopen
   if there is a conflict.
4. Tap **Save offline → Prepare flight PDF → Download PDF**. Keep the
   window open and stay connected to the Pi until the file finishes.
   Save it locally and open it in airplane mode [before leaving](../../docs/phone-setup.md#read-on-the-go).
   The PDF has one page per source image. Some viewers ignore its starting
   page. For a comic reader, choose **Download original CBZ** instead.
5. Offline progress stays in your viewer. Reconnect and choose **Save
   offline → Back from a trip?**. Enter the page you reached and tap
   **Update my place** to resume at the top of that page on the Pi.
   **Remove from Pi** deletes the active copy and its progress. Files on
   your phone and earlier backups remain readable.

The Pi accepts up to 100 books and 2 GiB total. Imports also need room
to keep at least 20% and 2 GiB free on the Pi. Each file may contain
512 naturally sorted still JPEG, PNG or WebP pages at most, 96 MiB packed,
256 MiB expanded, 8 MiB per page, 16,384 pixels per edge and 30 megapixels
per page. Use numbered filenames. Split large volumes into chapters.
The phone prepares PDFs locally up to 64 MiB and 512 megapixels total.
Use the original CBZ in a comic reader if PDF export hits a limit.
Keep your device and viewer updated and use trusted files. Archive checks
cannot guarantee that every page will decode or be safe in another reader.

**Optional [Chat](../chat/README.md)** uses the same owner bookmark. It
sees only the messages you send in that window. It has no Library data
mount and cannot read your books or notes. The existing Summarize notes
button continues to use the browser.

## Turn it on

**Setting up from a phone?** Use the [phone guide](../../docs/phone-setup.md#set-up-the-spare-from-the-phone)
through Library. It verifies both login roles on the Pi. Skip the Mac
instructions below when using that guide.

1. Finish [Media over Wi-Fi](../media/README.md) from the [one-owner checklist](../../docs/personal-setup.md).
   Test the logins, VPN and one permitted episode. Leave the Pi by the router.
   Keep your existing Kodi favourite and dedicated Media VPN device.
   If you're upgrading an older installation, read the [migration steps](../../docs/release-snapshots.md)
   **before changing the checkout**. Skip migration on a new Pi.
2. Run the following over SSH on the Pi from the project directory. The new
   private route stays unpublished until you enroll it.

```sh
./pi plan --enable anime
./pi pull anime
./pi enable anime
./pi doctor --services anime-bridge anime anime-gateway --summary
```

3. In a second Mac terminal, replace `USER@PI` with your SSH login and address.
   Keep the tunnel open while you test the login.

```sh
ssh -N -L 127.0.0.1:18092:127.0.0.1:8092 USER@PI
```

   Open `http://127.0.0.1:18092/` on your Mac. Use the **owner** login from
   Media. In a fresh private window, confirm **player** cannot sign in. Close
   the tunnel with Ctrl+C. Stop here if either test fails.
4. Check the [personal policy example](../../config/tailscale-personal-policy.example.json).
   Allow **8455** only on the Mac and phone. Verify the projector can reach
   only **8454**, including after merging the policy with your existing grants.
   From the Pi, check the plan before applying it.

```sh
./pi access enroll anime-gateway
./pi access plan anime-gateway
./pi access apply anime-gateway
./pi access bookmarks
```

5. Open **Library** on the phone with Tailscale on. Check the HTTPS address
   ends in `:8455/`, sign in as **owner** and add it to your home screen.
   Keep **Media queue** on **8453** as a separate bookmark. Delete the old
   `/anime/` bookmark. Check that the phone cannot open playback and the
   projector cannot open either owner address. Check port **8092** is
   unreachable directly from another LAN device. Keep the password off the TV.

No additional catalog account is needed for discovery. The Media setup
requires an active Mullvad device. If a feed is unavailable, the library
can still open. Check **Sources** before sending anything.

## Movies and TV shows

1. Under **Watch → Discover**, choose **Movies** or **TV shows**. Tap
   **+ Save** on a chart title, or tap **+ Add movie** or **+ Add TV show**,
   enter the title and year and choose **Save to watchlist**. Use the
   premiere year for a series.
2. Turn on **Watchlist → Automatic releases** once. You can also find the
   switch under **Sources**. It starts off. The Pi checks recent YTS movies
   about every 10 minutes while you have a saved movie and recent showRSS
   episodes about every 30 minutes while you have a saved show. No new
   login is needed. Both checks work with the phone closed.
3. Tap **Review matches** under a saved title to see just that title.
   **All matches** returns to the full list. Check the release name, year
   or episode and hash.
   Ready matches come first, with a preference for 1080p. Expand **Other
   releases** to compare versions. Tap **Send to queue** once for the one
   you want. The Pi checks the VPN and the match again before sending.
4. Refresh **Kodi → Favourites → Home Pi**. Open `movie` for films or
   `tv` for shows. Peer availability and metadata determine when the file
   appears. An existing queue entry keeps its category. Check the actual
   audio and subtitle tracks in Kodi. Feed labels cannot verify them.
5. **History** separates sent releases, entries in progress and watched
   titles. Saving minutes preserves your watched flag. Removing a
   saved title clears unsent matches and preserves history and the queue.

**How matching works.** The bridge requests fixed recent lists over HTTPS
through the Media VPN. It sends no watchlist titles or searches. The Pi
matches the lists locally, without opening item links, trackers or torrent
files. A film needs a matching title and year. The Pi also checks the IMDb
ID when available from a chart. TV needs one matching show and a single
numbered episode. Check for remakes when a release omits the premiere year.
The app skips ambiguous automatic matches. It holds stale results, failed
checks and reports of zero seeders. showRSS provides no verified size or
seeder count.

**If the same hash has different labels**, the Pi checks anime, movies,
TV, imports and prior sends together. It checks again when you tap **Send
to queue**. An import that agrees with a feed appears once. A conflicting
import stays visible with sending disabled. Use **Discard match**, check the
source and review any remaining suggestion before you send it.

**If the listed date is in the future**, both imports and suggestions wait.
The phone previews up to two dates on episode lists of 100 or fewer.
The Pi checks up to 2,048 entries and retains known future or conflicting
dates for saved shows across chart changes and restarts. A missing chart
cannot clear a hold. On larger schedules or more than 100 holds for a
show, a current date for that episode is required. Removing the title
clears its saved holds. Charts can omit dates. Check undated episodes
yourself.

**If a title is missing.** Check **Sources** for a failed update. The Pi
reads one recent page per feed. Older releases and busy periods can fall
outside those pages. Releases must be at most seven days old and seen within
two check intervals. Outages or restarting the Pi can leave gaps. You can
still import a link you have permission to share.

- Tap the saved title, then **Add magnet**, or use **Add magnets** for up to
  25 links, one per line, within 6,144 characters and the 8 KiB request limit.
  Use links with one v1 hash. Enter a filename separately only if a single
  link lacks a display name. Avoid private tracker links and passkeys.
  The Pi receives the pasted text and retains the release name, resolution
  claim, hash and match. It drops tracker and web seed fields.
- Tap **Review matches**. Use a title and year like `River.Test.2024.1080p.mkv`
  or an episode like `North.Station.S02E03.720p.mp4`. Include the premiere
  year before the season for remakes. Packs, ambiguous labels or unrecognized
  suffixes can prevent a match. A rejected line leaves the entire batch
  unsaved. Fix the reported line and retry. Review or discard imports in
  **Matches**. To resend, check the queue first and clear the history entry.

**Stopping checks.** Turn **Automatic releases** off to clear both release
caches or remove the last title of one kind to stop just that feed. The
watchlist, manual imports, history and queue survive switching checks off.
In-flight requests can finish. The Pi discards responses for disabled feeds.

**Charts are separate.** Tap **Enable movie and TV charts** to check both
[Cinemeta](https://v3-cinemeta.strem.io/manifest.json) lists every six hours
through the Media VPN. Search by name, genre or year. Tap a title for a
summary and selected episode dates. A failed refresh leaves the last list
visible with a warning. **Sources → Turn off movie and TV charts** clears
the charts and keeps your saved titles and release settings.

## Try one episode

1. **Discover → Anime** lists popular series, recent broadcasts and upcoming episodes.
   Search English, Japanese or alternate titles within the seven days on
   either side of today. Tap a title for its summary and aliases. Tap
   **+ Follow**. You can close the phone.
2. **Watchlist** shows the latest and next broadcast in your local time.
   **Subs est.** is an optional estimate. A broadcast time alone says nothing
   about the presence of English dialogue.
3. **Matches** groups releases by episode. Check the filename, episode,
   language claims, resolution, size, exact hash and last observation. After
   20 minutes without seeing that release again, the app hides its seed count
   and pauses approval until it returns. Expand **Other
   releases** to compare. Choose **Send to queue** once. A filename can
   misrepresent a file. No feed link, tracker list or executable gets
   forwarded. The app sends a minimal magnet built from the chosen v1 hash.
4. **Projector → Kodi → Favourites → Home Pi**. Refresh the folder and
   look under `tv`. An existing manual entry keeps its original category.
   TorrServer needs peers and metadata before a file appears. Check the
   audio and subtitle menus, sample a conversation and check timing after
   seeking. Try Japanese audio, full English dialogue and 1080p first.
   Filenames cannot establish subtitle accuracy, track contents or playback
   compatibility. Kodi handles decoding and resume.
5. **History** keeps a manual place in minutes and a watched flag on the Pi.
   Kodi does not sync progress back over WebDAV. To retry a lost entry or
   choose another version, open the **Media queue** bookmark first, then open **Save place**
   or the minutes in **History** and choose **Remove this entry**. This allows a new
   choice without removing anything from TorrServer. Unfollowing keeps history.

## If the episode is missing

- **Check Sources.** The Pi refreshes [AniList](https://docs.anilist.co/reference/object/page)
  hourly. Once you follow a title, it checks the recent
  [Anime Tosho](https://animetosho.org/about) feed about every 10 minutes.
  The app searches the current schedule and recent feed only. It cannot
  backfill everything missed during bursts, outages or restarts. The
  [manual queue](../media/README.md#4-open-the-queue-on-your-phone) still works
  independently when discovery is unavailable.
- **Optional sub times.** Register an application in your
  [AnimeSchedule.net account's API settings](https://animeschedule.net/api/v3/documentation).
  Paste its **application token** in **Sources → Connect AnimeSchedule**
  over the private owner URL. No account password, OAuth login or account
  scopes are used. The Pi checks the [English timetable](https://animeschedule.net/api/v3/documentation/anime)
  about every 30 minutes. Raw and dubbed fallback rows are ignored. Only a
  unique title and episode match can supply an estimate. With an episode
  offset, the Pi checks both numbers. A delay for release 13 can hold
  episode 1. Known delays and
  conflicting times stay on hold across empty results and restarts. Wait for
  an unambiguous update. An unavailable
  configured anime source pauses anime sends. Check its status, wait for retry or
  disconnect it in **Sources** to discard these holds and use broadcasts
  alone. Disconnect prevents further weekly requests. A request already in
  flight can finish. Revoke a lost token at the provider as well.
- **Check the season.** In **Watchlist**, tap the series. For a second
  part whose first episode is labelled 13 in releases, enter the alternate
  title used by that group and set the offset to **12**. Verify the example
  and save. With an alternate title, the offset applies only to that title.
  A blank alternate applies the offset to every name. Set it back to zero
  to use catalog numbering. There is no automatic guess across parts.
- **Check the ranking.** An exact normalized title and single episode are
  required. Ambiguous releases, specials, batches, conflicting hashes,
  known delays, early releases, zero reported seeds and explicit signs-only
  or missing subs are skipped or held. Eligible options favor your preferred
  group, language claims, 1080p, revisions and availability. Unconfirmed
  languages remain visible for manual review. Missing seed counts are unknown.
  A sent episode is hidden from further suggestions until cleared.

## Privacy and operation

The [owner app](compose.yaml) has no network interface beyond loopback.
Its gateway listens on Pi loopback **8092** for private HTTPS forwarding.
The gateway checks the owner password and forwards a short list of headers
over a private Unix socket. The projector and TorrServer have no mount for
the library or its socket. Keep the queue and Library on separate
[browser origins](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Same-origin_policy).

A second private socket connects the app to a bridge in the Media VPN
namespace. Both sockets use private directories and Linux peer credentials.
The bridge accepts fixed metadata reads, VPN status, a membership check
for one hash and a request to add that hash. It accepts no arbitrary URL
or queue administration command. The bridge can see the optional provider
token and chosen hashes. TorrServer, the bridge and the Media gateway
still share loopback. A compromise there could affect the queue. The host
owner and Docker administrators can read the private files.

The bridge checks VPN health before each operation. Gluetun's firewall
must contain egress during tunnel loss. Repeat the [Media checks](../media/README.md#before-regular-use)
for the bridge's DNS and HTTPS traffic during startup, failure and recovery.
The dedicated gateway network and container health checks cannot prove
that test passed. The phone and projector use their own connections.

Providers can observe request timing and connection addresses. AnimeSchedule
can identify your application token. The bridge fetches fixed HTTPS feeds
without sending your searches or follows. The phone loads no external scripts,
images or fonts. Opening a source credit uses the phone's own connection.

Anime follows (up to 100), preferences, up to 200 saved movies and shows,
up to 200 imported matches, the last 500 sent entries, manual progress,
any pending send, date and subtitle holds and the optional token live together in
`anime/data/owner.json` (0600, plain text). Keep the directory at 0700.
Read and Home each hold 100 entries in separate plain-text files,
`anime/data/read.json` and `anime/data/home.json`, created at 0600 on
first save. Imports and progress live under `anime/data/books/` in
private directories with 0600 files. These are included in Library backups.
Allow room for temporary archive copies. An interrupted import can leave
a private staging directory until the next import. Leave credentials and
sensitive account records out. Private
files are readable by the Pi owner. A stale edit is rejected. Copy any
unsaved text before refreshing. A lost reply requires checking the list
before saving again. The schedule, charts and up to 2,500 release rows per feed rebuild in memory.
The phone checks
a small change marker and loads summaries when you open a title. Check Pi
memory, temperature and DNS latency during actual playback.

## Recovery and removal

- **A send timed out.** The phone asks the Pi for its saved decision.
  If that fails too, reconnect and tap **Refresh**. A pending decision
  pauses new sends. Open **History → Check queue**. The app saves your
  decision before sending. A matching hash moves to history. If the queue
  cannot be reached, wait. If it reports the hash missing, check **Media queue**
  separately. **Clear pending** checks once more before letting you choose
  again. There is no automatic resend. An in-memory entry can disappear
  before TorrServer obtains its metadata.
- **Back up or restore.** Stop making changes, resolve pending sends and close
  Kodi. Run `./pi backup anime` for both modules. The library and queue pause together
  for the two archive copies. Avoid new submissions throughout the backup. Keep it encrypted.
  In a [quarantine restore](../../docs/recovery.md), check the watchlist, matches, history, permissions
  and the actual queue together before resuming. Open an imported book,
  check its saved position, then verify a saved chapter and
  a household record and check that the player cannot access either list. A Media-only backup omits
  Anime. Keep the [matching release and snapshot](../../docs/release-snapshots.md)
  for rollback. Updates cover both modules when both are selected.
- **Stop the whole Library.** Disable optional Chat first with `./pi disable chat`
  if selected. Run `./pi disable anime`. Verify the Library address
  closes and the queue, Kodi, DNS and private access still work. Files and
  existing torrents remain. Re-enable using the retained version and data.
  If you never saved Watch settings or titles, `owner.json` may be absent
  even with Read and Home entries. Verify this against your backup first.
  If Watch really was unused, run `./pi access unenroll anime-gateway` before re-enabling and
  repeat the login checks. Recover missing data before re-enabling any
  previously used library.
- **Configuration failure.** Use [the emergency stop](../media/README.md#emergency-stop)
  to contain playback or discovery. When retiring Anime, disconnect and
  revoke any provider token, remove the grant and bookmark and account for
  earlier backups. Disable Anime before disabling Media.
