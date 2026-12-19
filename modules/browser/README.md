# Optional private browser

Use this optional desktop to browse inside its own Mullvad WireGuard tunnel.
You can skip it for [Media](../media/README.md) and Library. If you use both
VPNs, give each a distinct Mullvad device, key and address. Follow
[browser VPN operations](../../docs/browser-vpn.md) for manual setup and
the live tests. This module preserves `./webtop/config` and UID/GID settings.

Webtop shares Gluetun's network namespace. Gluetun publishes only
`127.0.0.1:3002` for Webtop's internal HTTPS port 3001. After enrollment,
Tailscale Serve can offer private HTTPS on 8449. Only the loopback proxy
hop accepts the backend's self-signed certificate. Webtop requires its own
password. Its resolver points exclusively to Gluetun at 127.0.0.1.
Gluetun forwards DNS using TLS through its VPN routing policy.

IPv6 is deliberately disabled inside this namespace. IPv6 VPN egress is unsupported by this configuration. Do not remove that policy without a separate dual-stack configuration and complete IPv4/IPv6/DNS fault testing.

Copy settings from `.env.example` into the private root `.env`. `GLUETUN_WIREGUARD_KEY_FILE` points to a regular mode-0600 file containing the base64 private key from Mullvad's generated WireGuard configuration. Use that configuration's actual IPv4 CIDR as `WIREGUARD_ADDRESSES`; the account's device public key is not a private key. Keep recovery copies independent of the Pi.

Webtop defaults to 1 GiB of shared memory. This limits only `/dev/shm`. Existing explicit settings take precedence. No new CPU/RAM caps are imposed without measurements. Observe DNS latency, actual memory pressure, disk, and thermal behavior before regular use. Default seccomp is retained; desktop streaming and Chromium compatibility remain a live test gate.

Backup covers `/config`; private WireGuard credentials must also be captured by the managed encrypted configuration backup or kept independently recoverable. Disable/re-enable preserves desktop state. Gluetun has no persistent application data in this module. Whenever its container is recreated, stop/recreate Webtop with it and verify that Webtop references the new exact Gluetun ID before restoring access.

Manifest and static tests have passed. Live VPN operation, browser streaming/authentication, and fault scenarios are NOT RUN until credentials and an authorized test host are available. Every launch waits for the local Gluetun health endpoint. Verify both cold boot and tunnel loss, including Docker restarts, before trusting network containment.
