# Diagnostics

For a quick health check, run `./pi doctor --summary`. Enabling this module
starts **both** tools. Netdata reads host data with additional privileges.
Speedtest Tracker generates traffic every six hours by default. Check
its actual outbound path, schedule, retention and [capacity](../../docs/operations.md#retention-and-capacity)
before enabling either. Preserve the Speedtest application key with its
database. Verify the [backup](../../docs/recovery.md) and restrict both apps
to the owner first. Netdata relies on tailnet policy and can be published on
**8446** during enablement when private HTTPS is configured.

```sh
./pi plan --enable diagnostics
./pi pull diagnostics
./pi enable diagnostics
./pi doctor --services speedtest-tracker netdata --summary
```

Use a [private tunnel](../../docs/access.md#https-registration) to Speedtest's
loopback port 8765. Replace default credentials and test login. For Tailscale
HTTPS on port 8445, set `SPEEDTEST_APP_URL=https://ACTUAL_NODE.ts.net:8445`
and `SPEEDTEST_TRUSTED_PROXIES` (to the observed `PROJECT_diagnostics` bridge
gateway IP) in private `.env`. Back up the service, then apply with
`./pi recreate speedtest-tracker` so forms and assets use HTTPS.
Enroll, plan and apply only `speedtest-tracker`. Keep Netdata's
backend on loopback port 19999. Prove allowed and denied access to each route
and backend. Check DNS latency during a planned speed test before relying on
the schedule.

Run `./pi backup diagnostics` and check restored Speedtest history and Netdata
configuration in quarantine. Netdata's regenerable metrics cache is excluded.
`./pi disable diagnostics` preserves data. Confirm the original key, image and
[storage](../../docs/access.md#return-a-disabled-app-to-service) before re-enabling.
