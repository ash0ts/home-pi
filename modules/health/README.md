# Health

The standard preset already includes Uptime Kuma. On a running standard
installation, start with the last command below. If you chose core only,
review the plan, [backup](../../docs/recovery.md) and [access policy](../../docs/access.md)
before fetching the pinned image and enabling monitoring.

```sh
./pi plan --enable health
./pi pull health
./pi enable health
./pi doctor --services uptime-kuma --summary
```

**Phone setup** uses a temporary SSH forward from phone `127.0.0.1:13001`
to Pi `127.0.0.1:3001`. Open `http://127.0.0.1:13001/` to create or verify
the owner login. Add one useful [monitor](../../docs/operations.md#register-native-monitors-and-notifications)
and verify both failure and recovery on the chosen phone with permission.
Sign out and close the forward. Keep port 8444 unpublished.

For a separate [admin policy](../../docs/access.md#https-registration)
with private HTTPS, verify the login first. Enroll, plan and apply only
`uptime-kuma`. Test an allowed and a denied client.

The container keeps the existing data directory and a 64 MiB temporary
filesystem. Its root filesystem is read-only. It drops Linux capabilities
except `NET_RAW` for ping and blocks privilege escalation. After a reviewed
update check the database, ping, HTTP monitors and notifications. Keep the
admin login private and restrict monitor targets to systems you trust.
Kuma shares power and connectivity with the Pi. [Whole-host detection](../../docs/monitoring.md)
needs an independent receiver.

After setup, run `./pi backup health` and verify a monitor and its history in
an isolated restore. Keep notifications disconnected in the restored copy.
`./pi disable health` stops monitoring and retains data. Account for missed
alerts and [verify the original image and storage](../../docs/access.md#return-a-disabled-app-to-service)
before re-enabling it.
