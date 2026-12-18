# Diagnostics

Enable these tools only for a specific measurement. Netdata reads host data
with additional privileges. Speedtest Tracker generates traffic on the ISP
connection. Review the schedule, retention and [capacity](../../docs/operations.md#retention-and-capacity)
before enabling either. Preserve the Speedtest application key with its
database. Verify the [backup](../../docs/recovery.md) and restrict both apps
to the owner first. Netdata relies on tailnet policy and can be published
during enablement when private HTTPS is configured.

```sh
./pi plan --enable diagnostics
./pi pull diagnostics
./pi enable diagnostics
./pi doctor --services speedtest-tracker netdata --summary
```

Use a [private tunnel](../../docs/access.md#https-registration) to Speedtest's
loopback port 8765. Replace default credentials and test login before
recording enrollment. Keep Netdata's backend on loopback port 19999. Prove
allowed and denied access to each route and backend. Check DNS latency during
a planned speed test before relying on the schedule.

Run `./pi backup diagnostics` and check restored Speedtest history and Netdata
configuration in quarantine. Netdata's regenerable metrics cache is excluded.
`./pi disable diagnostics` preserves data. Confirm the original key, image and
[storage](../../docs/access.md#return-a-disabled-app-to-service) before re-enabling.
