# evpn_health_check

Read-only validation suite for the EVPN fabric: BGP session state, EVPN
prefix counts, VXLAN interface presence/absence, and end-to-end ping checks.
Tasks are conditional on inventory group membership, so it's safe to apply
to `hosts: all` (see `playbooks/health-check.yml`).

See [`meta/argument_specs.yml`](meta/argument_specs.yml) for the full input
schema (`evpn_stretches`, `evpn_transport_type`).

No infrastructure changes are made by this role.

## Workload peers

Infra relay checks iterate the `cloud_workload` inventory group: BGP
Established and EVPN prefixes are required for every peer. On-prem, the
remote VTEPs must be present per VNI. Workload-side checks (against the
standalone VTEP) live in the test collection
(`network.evpn_gateway_test.healthcheck`, on a populated cloud_workload group), since
the production workload side is OCP-native and not SSH-reachable.

For `evpn_transport_type: aws_vpn`, the appliance requires both Libreswan Child SAs and both AWS BGP peers, and
the relay requires EVPN prefixes from every appliance. `evpn_aws_vpn_health_check` (default true for `ipsec`) also runs the
AWS role's [`vpn_status`](../evpn_aws_infra/README.md#read-only-vpn-status-tasks_from-vpn_status) on the controller.
