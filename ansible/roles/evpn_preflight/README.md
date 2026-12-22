# evpn_preflight

Verifies the requested configuration and shared prerequisites for both
on-premises and cloud appliances.

## Requirements and inputs

This role runs for appliances in `onprem` and `cloud_infra`. See the
[role argument spec](meta/argument_specs.yml) for inputs and defaults.

The controller uses its kubeconfig to discover the workload IP MTU from
OpenShift. If the controller cannot access the cluster, set
`evpn_preflight_workload_mtu` explicitly; otherwise preflight fails when it
tries to discover the MTU.

## Entry points

| Entry point | Used by playbooks |
| --- | --- |
| [`main`](#main) | `preflight`, `deploy`, `provision_aws` |

### `main`

Verifies that the workload IP MTU fits the applicable transport limits and
requires acknowledgement of those limits. It uses the MTU specified in
inventory or discovers it from OpenShift. This check runs locally without
connecting to the appliances or probing the network path.
