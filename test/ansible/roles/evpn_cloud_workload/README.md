# evpn_cloud_workload

Configures the workload-VPC standalone EVPN VTEP, emulating OpenShift's
workload EVPN: per-stretch VXLAN interfaces and bridges, FRR configuration,
and peering with the infra relay.

> **Not part of the supported production design.** This standalone VTEP
> validated the original proof of concept, but is removed from production,
> where OCP-native EVPN is the workload VTEP instead. Treat this role as a
> dev/test and migration-validation tool, not a production component
> (`context.md`, "The prototype at a glance").

See [`meta/argument_specs.yml`](meta/argument_specs.yml) for the full input
schema (`evpn_stretches`, `evpn_bgp_ip`, `evpn_bgp_asn`, `evpn_test_workload_gateway_ips`).

## Requirements

- The sole host in `cloud_infra` supplies `evpn_bgp_ip` and `evpn_bgp_asn`.
- `evpn_bgp_ip` set as a host variable on the host this role runs against.
- `evpn_test_workload_gateway_ips` maps stretch names to simulator gateway addresses.

## Teardown

The `teardown` entry point resets FRR through the production role's minimal
configuration flow and removes this role's bridges and VXLAN interfaces. Keep
the deployed `evpn_stretches` in inventory until cleanup completes. FRR remains
enabled and running; monitoring and host-wide forwarding settings are retained.
