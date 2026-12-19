# Reading

Use FreshRSS for subscriptions and saved articles. To import manga or
manhwa, save chapters offline or resume a book on your phone, open
[Library → Read](../anime/README.md#reading-on-a-phone). You can skip
FreshRSS for books.

FreshRSS stores subscriptions, articles, read/starred state, account configuration and SQLite databases under `freshrss/data`. Installed extensions live under `freshrss/extensions`; both directories are essential backup state. This module is opt-in and runs independently of DNS and the browser VPN.

For a first research workflow, follow one publication. Star a paper on your
phone, open it on your laptop, and save a short note with the citation in your
usual notes folder. Check that the star survives an isolated restore before
relying on it. If you already use [folder sync](../files/README.md), share
only your chosen notes across devices. Keep the live SQLite database on the Pi.

[FreshRSS 1.31](https://github.com/FreshRSS/FreshRSS/releases/tag/1.31.0)
changed how the login form submits passwords. Use private HTTPS or the
loopback SSH tunnel below. Never enter credentials over plain LAN HTTP.

## Add FreshRSS

First inventory and back up any existing installation. Pick one setup path.

- **From your phone**, use `./pi guide --from-phone --add reading` over LAN
  SSH on the [supported phone setup](../../docs/phone-setup.md#add-one-optional-app-from-your-phone).
  The guide handles startup and route publication.
- **For manual setup**, review the paths with `./pi plan --enable reading`,
  fetch the pinned image with `./pi pull reading`, then run `./pi enable reading`.

1. Forward `127.0.0.1:18082` on the phone to `127.0.0.1:8082` on the Pi
   through the SSH app. On a personal computer the equivalent is
   `ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18082:127.0.0.1:8082 USER@PI`.
   Open `http://127.0.0.1:18082/` on the device running the forward.
2. For a new account, choose SQLite, form authentication and a unique strong
   password. Disable anonymous access and APIs. Remove unwanted starter feeds.
   If you expected existing subscriptions and see a setup wizard, stop and
   check the mounts. Doctor checks HTTP liveness even during setup.
3. Verify that signed-out clients cannot read articles. Sign out, close the
   forward and confirm the local URL stops working. Resume the phone guide
   or, for manual setup, review the grant for TCP 8450 and run
   `./pi access enroll freshrss`, `./pi access plan freshrss` and
   `./pi access apply freshrss` after reviewing the plan.
4. Set the base URL to the actual private HTTPS address from
   [`./pi access bookmarks`](../../docs/access.md#who-can-open-what).
   Test an allowed device, a denied device and a signed-out browser.

## Retention and refresh

In your user's **Configuration → Archiving**, confirm the retention settings. The pinned 1.31.0 release defaults to three months, a maximum of 200 and minimum of 50 articles per feed, while retaining favourites and labelled articles. Those exceptions can grow indefinitely; this is a bounded ordinary history policy, not a disk quota. Per-feed overrides may change it. Keep saved items intentionally, review disk use, and shorten ordinary history when needed. Do not rely on the legacy CLI `--purge-after-months` option to describe the current `archiving` settings. [Release defaults](https://github.com/FreshRSS/FreshRSS/blob/1.31.0/config-user.default.php)

Feed refresh runs at minutes `17,47` each hour in `TZ`; change `FRESHRSS_CRON_MIN` in the root `.env` to adjust it. FreshRSS also respects each feed's refresh interval. A manual refresh for an existing user uses the supported CLI and does not require a password:

```sh
docker exec --user www-data freshrss cli/actualize-user.php --user YOUR_USERNAME
```

## Export and recovery

To follow series or research topics from [Library](../anime/README.md#one-bookmark),
open **Read → Shortcuts → Choose feeds for FreshRSS**, select feeds and
tap **Save OPML file**. Import that file in FreshRSS under **Import / export**.
Check one feed and keep the file private. FreshRSS contacts publishers
directly, outside both the browser and Media VPNs. This imports subscriptions
only. Save books for a flight separately in Library.

Export subscriptions to an OPML file, using a private directory and an output filename that does not already exist:

```sh
umask 077
set -C
docker exec --user www-data freshrss cli/export-opml-for-user.php --user YOUR_USERNAME > local/subscriptions.opml
```

OPML includes feed URLs and folder structure. It does not replace the SQLite backup and does not contain read/starred history. Subscription URLs themselves can contain private tokens. Use the web **Import / export** page to import your own OPML. [Supported CLI](https://github.com/FreshRSS/FreshRSS/tree/1.31.0/cli)

Run `./pi backup reading` with the configured off-device encrypted repository. The stop adapter pauses only FreshRSS long enough to archive both mounts and resumes it before upload. Restore an exact snapshot into a fresh quarantine directory with `./pi restore SNAPSHOT_ID TARGET`; retain the numeric ownership from its archives, test a separate container with restored state, and verify accounts, subscriptions, articles, read/starred state and extensions before any cutover. Never start a second instance against the live SQLite directory. `./pi disable reading` preserves both directories; re-enabling uses the same paths. Image upgrades can migrate state, so rollback may require restoring the matching pre-upgrade data as well as the previous image. See [recovery](../../docs/recovery.md).

The image follows [FreshRSS's Docker documentation](https://github.com/FreshRSS/FreshRSS/blob/1.31.0/Docker/README.md). It sets the Debian `www-data` group permissions it needs; retain numeric owners/modes during restore instead of applying a guessed host UID.
