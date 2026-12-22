# evpn_onprem_appliance

Configures the on-premises EVPN Gateway Appliance as a VXLAN tunnel endpoint
(VTEP). It connects local VLANs to the stretched networks and exchanges BGP
EVPN routes with the cloud appliances.

## Requirements and inputs

This role targets appliances in the `onprem` inventory group. See the
[role argument spec](meta/argument_specs.yml) for inputs and defaults.

In addition to the `onprem` inventory group, this role uses:

- The `cloud_infra` inventory group for the cloud peers' BGP addresses and
  ASNs. Use one cloud appliance for WireGuard or one or two for a routed
  transport.
- The `cloud_workload` inventory group for the `evpn_bgp_ip` values of OpenShift
  nodes in the cloud that participate in BGP EVPN route exchange. If the group
  is empty, the baseline discovers the nodes from running frr-k8s pods using
  the controller's kubeconfig, `evpn_bgp_workload_namespace`, and the
  `evpn_bgp_workload_label` selector.

Each appliance needs a VLAN trunk and a separate transport uplink. Up to two
on-premises appliances can be specified for all-active multihoming except when
using the WireGuard transport. A multihomed pair requires an LACP link
aggregation group (LAG) on the upstream switch with one member link as a VLAN
trunk to each appliance.

## Entry points

| Entry point | Used by playbooks |
| --- | --- |
| [`main`](#main) | `deploy` |
| [`validate`](#validate) | `validate_inventory`, `preflight`, `deploy`, `health_check` |
| [`preflight`](#preflight) | `preflight`, `deploy` |
| [`health_check`](#health_check) | `health_check`, `deploy` |
| [`teardown`](#teardown) | `teardown` |

### `main`

Configures FRR for eBGP EVPN peering with the cloud appliances and configures
the appliance as a VTEP. Also configures Linux networking through NetworkManager,
including the VLAN trunk, bridge, VXLAN interfaces, and switched virtual
interfaces (SVIs).

With two on-premises appliances, configures the access bond, EVPN Ethernet
Segment, and shared anycast gateways.

#### WireGuard

When using the WireGuard transport, the role configures a tunnel to the cloud
appliance and configures BGP peering using the tunnel addresses.

#### AWS Site-to-Site VPN

When using the AWS VPN transport, the role uses Libreswan to configure two
IPsec tunnels from each appliance to the AWS Transit Gateway. The appliance
peers with AWS over both tunnels to advertise its VTEP address and learn
routes to the cloud VTEPs. VXLAN traffic follows the best BGP path to its
destination VTEP, or uses ECMP to select a tunnel when both paths are
equal-cost. If a tunnel fails, BGP withdraws its routes and traffic shifts
to the remaining tunnel. In a multihomed pair, tunnel loss takes an appliance's
local Ethernet Segment down only if both of its tunnels are down.

An on-premises appliance can sit behind a customer NAT device. In that case,
each appliance in a multihomed pair needs a distinct static public IPv4
address on the NAT side.

### `validate`

Validates the inventory against the role's requirements locally.

### `preflight`

Verifies the requested configuration and its prerequisites against the current
state of the appliances.

### `health_check`

Checks the on-premises appliance's health, including whether the FRR container
is running and BGP sessions with the cloud appliances are established.

For a multihomed pair, it checks that the local Ethernet Segment is operational.

With `wireguard`, also checks that a handshake has occurred.

With AWS VPN, both tunnels and their AWS BGP sessions must be up. The controller
also checks AWS tunnel telemetry using its AWS credentials when
`evpn_aws_vpn_health_check` is enabled (the default for AWS VPN).

RTT from the appliance's VTEP address to each workload VTEP is measured and
recorded as `evpn_health_check_baseline` in the run statistics.

### `teardown`

Removes the configuration applied on the appliances by this role.
