# Home Pi Library

Open **Library** on your phone for anime, movies and TV shows. The existing
`anime` module, private address on **8455**, owner login, queue and Kodi
connection serve all three. A bookmark named **Anime** still works if it
ends in `:8455/`. Replace an old `/anime/` path with the Library address
from `./pi access bookmarks`.

Follow anime for automatic episode suggestions. For [movies and TV](#movies-and-tv-shows),
save a title and turn on **Automatic releases**. **Only Send to queue starts a
torrent through this app.** Choose releases you have permission to share.
BitTorrent can upload too.

## Turn it on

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

1. Under **Discover**, choose **Movies** or **TV shows**. Save a title
   from the optional charts, or tap **Add movie** or **Add TV show** and
   enter the title and year yourself. Use the premiere year for a series.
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
The phone shows at most two chart dates per series. The Pi checks all dates
in the current chart's episode list (up to 100 entries per show). Conflicting
dates put that episode on hold until a chart update resolves them. Charts
are optional and can omit dates. Check the episode yourself if no date is
available.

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
  unique title and episode match can supply an estimate. Known delays and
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
any pending send, subtitle holds and the optional token live together in
`anime/data/owner.json` (0600, plain text). Keep the directory at 0700.
The schedule, charts and up to 2,500 release rows per feed rebuild in memory.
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
  and the actual queue together before resuming. A Media-only backup omits
  Anime. Keep the [matching release and snapshot](../../docs/release-snapshots.md)
  for rollback. Updates cover both modules when both are selected.
- **Stop discovery.** Run `./pi disable anime`. Verify the Library address
  closes and the queue, Kodi, DNS and private access still work. Files and
  existing torrents remain. Re-enable using the retained version and data.
  An untouched library may have no owner file. If you confirm it was always
  empty, run `./pi access unenroll anime-gateway` before re-enabling and
  repeat the login checks. Recover missing data before re-enabling any
  previously used library.
- **Configuration failure.** Use [the emergency stop](../media/README.md#emergency-stop)
  to contain playback or discovery. When retiring Anime, disconnect and
  revoke any provider token, remove the grant and bookmark and account for
  earlier backups. Disable Anime before disabling Media.
