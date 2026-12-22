# evpn_cloud_infra

Configures the cloud EVPN Gateway Appliance to relay BGP EVPN routes between
the on-premises appliances and workload peers. Workload peers are the OpenShift
nodes in the cloud that participate in BGP EVPN for the stretched networks. The
cloud appliances preserve the original EVPN next hops and do not act as VXLAN
tunnel endpoints (VTEPs).

## Requirements and inputs

This role targets cloud appliances in the `cloud_infra` inventory group. Up to
two cloud appliances can be specified for high availability except when using
the WireGuard transport. See the [role argument spec](meta/argument_specs.yml)
for inputs and defaults.

In addition to the `cloud_infra` inventory group, this role uses:

- The `onprem` inventory group (required) for each on-premises peer's
  `evpn_bgp_ip` and `evpn_bgp_asn`.
- The `cloud_workload` inventory group for workload peers and their `evpn_bgp_ip`
  values. If the group is empty, the controller discovers peers from running
  frr-k8s pods using its kubeconfig, `evpn_bgp_workload_namespace`, and the
  `evpn_bgp_workload_label` selector.

## Entry points

| Entry point | Used by playbooks |
| --- | --- |
| [`main`](#main) | `deploy` |
| [`validate`](#validate) | `validate_inventory`, `preflight`, `deploy`, `health_check` |
| [`health_check`](#health_check) | `health_check`, `deploy` |
| [`teardown`](#teardown) | `teardown` |

### `main`

Configures FRR for eBGP peering with on-premises appliances and workload peers,
relaying EVPN routes with their next hops unchanged.

With `wireguard`, the cloud appliance also terminates the WireGuard tunnel
and forwards VXLAN traffic between the tunnel and the workload network.

With two cloud appliances, the role configures FRR on each cloud appliance
to use multihop Bidirectional Forwarding Detection (BFD) for its BGP sessions
with workload peers.

### `validate`

Validates the inventory against the role's requirements locally.

### `health_check`

Checks the cloud appliance's health, including whether the FRR container is
running and BGP sessions with on-premises peers are established and
healthy. With `wireguard`, also checks that a handshake has occurred.

### `teardown`

Removes the configuration applied on the appliances by this role.
