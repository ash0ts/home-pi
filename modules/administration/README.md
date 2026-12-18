# Administration

Leave this module off unless you need a private Docker console or log viewer.
Portainer and Dozzle both receive the Docker socket. Treat both as privileged.
Restrict them to the owner and keep them off the household dashboard. Review
[access](../../docs/access.md) and [recovery](../../docs/recovery.md) first.
With private HTTPS configured, Dozzle can be published during enablement and
relies on tailnet policy. Verify the grants before proceeding.

```sh
./pi plan --enable administration
./pi pull administration
./pi enable administration
./pi doctor --services portainer dozzle --summary
```

Use the [private tunnel](../../docs/access.md#https-registration) to Portainer's
HTTPS backend on loopback port 9443 to create the owner account. Check the
backend certificate privately. Confirm login before recording enrollment.
Keep Dozzle's HTTP backend on loopback port 8888. Check each HTTPS route as
the owner, then verify denied clients cannot reach either route or backend.
Keep service changes in the reviewed Compose workflow and treat logs as private.

Run `./pi backup administration`. Verify Portainer settings in quarantine
without attaching a production socket. Dozzle has no declared persistent
state. `./pi disable administration` preserves Portainer data. Verify the
[retained deployment](../../docs/access.md#return-a-disabled-app-to-service)
before returning it to service.
