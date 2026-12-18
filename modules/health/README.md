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

Create the owner account through the [private tunnel](../../docs/access.md#https-registration)
to loopback port 3001. Confirm login before recording enrollment and publishing
the route. Test an allowed and a denied client. Add one useful [monitor](../../docs/operations.md#register-native-monitors-and-notifications)
and verify both failure and recovery on the chosen phone with permission.
Kuma shares power and connectivity with the Pi. [Whole-host detection](../../docs/monitoring.md)
needs an independent receiver.

After setup, run `./pi backup health` and verify a monitor and its history in
an isolated restore. Keep notifications disconnected in the restored copy.
`./pi disable health` stops monitoring and retains data. Account for missed
alerts and [verify the original image and storage](../../docs/access.md#return-a-disabled-app-to-service)
before re-enabling it.
