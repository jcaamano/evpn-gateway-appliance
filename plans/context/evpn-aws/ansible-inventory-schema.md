# Ansible inventory schema

This table defines the inventory variables, their scopes and prototype mappings.
Reflect all schema changes here; add new variables with an empty prototype name.
Scopes: `a` = all, `g` = group, `h` = host. Rows list leaf fields, not containers;
a blank new name marks a removed prototype variable.

```text
Scope  New name/path                                        Prototype name/path
-----  ---------------------------------------------------  -------------------
h      ansible_connection                                   ansible_connection
h      ansible_host                                         ansible_host
h      ansible_user                                         ansible_user
a      evpn_aws_admin_cidrs[]                               evpn_aws_infra_admin_cidr
a      evpn_aws_allow_open_admin_cidr                       evpn_aws_infra_allow_open_admin_cidr
a      evpn_aws_ami                                         evpn_aws_infra_router_ami
a      evpn_aws_infra_vpc_cidr                              [evpn_aws_infra_infra_vpc_cidr, infra_vpc_cidr]
a      evpn_aws_instance_type                               evpn_aws_infra_router_instance_type
a      evpn_aws_project_name                                evpn_aws_infra_project_name
a      evpn_aws_region                                      evpn_aws_infra_aws_region
a      evpn_aws_ssh_key_name                                evpn_aws_infra_ssh_key_name
g      evpn_aws_vpn_bgp_asn                                 evpn_onprem_appliance_ipsec.tunnels[].aws_bgp_asn
h      evpn_aws_vpn_customer_gateway_ip                     [evpn_aws_infra_vpn_customer_gateway_ip, evpn_onprem_appliance_ipsec.customer_gateway_ip]
a      evpn_aws_vpn_health_check                            evpn_health_check_vpn_telemetry
h      evpn_aws_vpn_tunnels[].inside_cidr                   [evpn_aws_infra_vpn_tunnel_inside_cidrs, evpn_onprem_appliance_ipsec.tunnels[].inside_cidr]
h      evpn_aws_vpn_tunnels[].outside_ip                    evpn_onprem_appliance_ipsec.tunnels[].outside_ip
h      evpn_aws_vpn_tunnels[].secret_preshared_key          evpn_onprem_appliance_ipsec.tunnels[].secret_preshared_key
a      evpn_aws_workload_vpc_cidr                           [evpn_aws_infra_workload_vpc_cidr, workload_vpc_cidr]
h      evpn_bgp_asn                                         [bgp.infra_asn, bgp.onprem_asn, evpn_onprem_appliance_ipsec.tunnels[].cgw_bgp_asn]
h      evpn_bgp_ip                                          [private_ip, tunnel.onprem_ip]
h      evpn_bgp_max_prefix                                  bgp.max_prefix
a      evpn_bgp_workload_asn                                bgp.workload_asn
a      evpn_bgp_workload_label                              frr_kubernetes_label
a      evpn_bgp_workload_namespace                          frr_kubernetes_namespace
a      evpn_health_check_workload
h      evpn_monitoring_frr_exporter                         monitoring.frr_exporter
h      evpn_monitoring_node_exporter                        monitoring.node_exporter
a      evpn_preflight_accept_internet_mode_limits           evpn_preflight_accept_internet_mode_limits
a      evpn_preflight_workload_mtu                          evpn_preflight_workload_mtu
a      evpn_stretches[].name                                stretches[].name
a      evpn_stretches[].onprem_gateway                      stretches[].onprem_gateway
a      evpn_stretches[].subnet                              stretches[].subnet
a      evpn_stretches[].vlan                                stretches[].vlan
a      evpn_transport_mtu_mode                              tunnel.mtu_mode
a      evpn_transport_type                                  tunnel.type
h      evpn_trunk_interface                                 trunk_interface
h      evpn_wireguard_endpoint_ip                           ansible_host
h      evpn_wireguard_tunnel_ip                             [tunnel.onprem_ip, tunnel.cloud_ip]
a      evpn_wireguard_port                                  tunnel.port

a                                                           infra_relay_host
a                                                           ocp_pod_network_cidr
a                                                           stretches[].cloud_gateway
h                                                           tunnel.network_cidr
```

## Prototype-to-new-name rationale

- Use `evpn_` to avoid collisions, name fields by purpose, and consolidate role-specific names into host-scoped variables such as `evpn_bgp_asn`.
- Ansible replaces dictionaries/lists by default. Flatten mixed-scope dictionaries; retain same-scope stretch and tunnel records, with each host supplying its complete tunnel list.
- `ansible_host` is management only. `evpn_bgp_ip` is the EVPN BGP address and default router ID, also used as the VXLAN endpoint on VTEPs, preserving the prototype's shared address. Independent BGP/VTEP addresses remain unsupported.
- Transport types `aws_vpn` (prototype `ipsec`) and `wireguard` use prefixes `evpn_aws_vpn_` and `evpn_wireguard_`; `direct-connect` is unchanged. Shared settings use `evpn_transport_`; MTU-mode implementation remains pending.
- WireGuard's `evpn_wireguard_endpoint_ip` is the host's outer endpoint, replacing the relay's `ansible_host` use. `evpn_wireguard_tunnel_ip` includes the interface prefix; both are host-scoped scalars, while `evpn_wireguard_port` is shared. Exception for now: the relay's appliance-facing BGP peering keeps the address from `evpn_wireguard_tunnel_ip`, not `evpn_bgp_ip`. On appliances, validate that `evpn_bgp_ip` equals the address portion of `evpn_wireguard_tunnel_ip`, preserving the current shared address on `wg0`.
- AWS VPN: keep the TGW ASN in `evpn_aws_vpn_bgp_asn` under `onprem`, outside host tunnel lists; reuse `evpn_bgp_asn` for the customer gateway ASN. Provisioning and configuration share `evpn_aws_vpn_customer_gateway_ip` and `evpn_aws_vpn_tunnels[].inside_cidr`. Match AWS-fetched endpoints/keys by CIDR, not position; explicit handoffs remain supported. Keep keys in memory or Ansible Vault, never logs or cached facts.
- Remove `infra_relay_host`: infer the relay or relay pair from inventory membership.
- Remove `ocp_pod_network_cidr`: default-network egress is SNATed to node IPs; EVPN stretching does not need the Pod CIDR.
- Remove `stretches[].cloud_gateway`: workload simulation only.
- Remove `tunnel.network_cidr`: derive routing/advertisement/filter prefixes from each appliance's `evpn_bgp_ip` as a `/32`; WireGuard's interface prefix comes from `evpn_wireguard_tunnel_ip`.

## Host group names

Use these names for the existing topology:

| New group | Prototype group |
| --- | --- |
| `onprem` | `onprem_appliances` |
| `cloud_infra` | `cloud_infra` |
| `cloud_workload` | `cloud_workload` |

## Example inventory

These examples illustrate variable scope, not file placement.
Values are synthetic; omitted settings use defaults.
The empty `cloud_workload` group uses Kubernetes peer discovery.
Each appliance has two IPsec tunnels; their inside networks are configured below.
Their endpoints and keys are fetched from AWS, not stored in this inventory.

Host variables:

```yaml
---
all:
  children:
    onprem:
      hosts:
        appliance-a:
          ansible_host: 198.51.100.10
          evpn_bgp_asn: 65044
          evpn_bgp_ip: 192.0.2.1
          evpn_aws_vpn_customer_gateway_ip: 198.51.100.10
          evpn_aws_vpn_tunnels:
            - inside_cidr: 169.254.10.0/30  # public-safe: ok — synthetic VPN tunnel network
            - inside_cidr: 169.254.11.0/30  # public-safe: ok — synthetic VPN tunnel network
          evpn_trunk_interface: enp2s0
        appliance-b:
          ansible_host: 198.51.100.11
          evpn_bgp_asn: 65045
          evpn_bgp_ip: 192.0.2.5
          evpn_aws_vpn_customer_gateway_ip: 198.51.100.11
          evpn_aws_vpn_tunnels:
            - inside_cidr: 169.254.12.0/30  # public-safe: ok — synthetic VPN tunnel network
            - inside_cidr: 169.254.13.0/30  # public-safe: ok — synthetic VPN tunnel network
          evpn_trunk_interface: enp2s0
    cloud_infra:
      hosts:
        relay:
          ansible_host: 198.51.100.20
          evpn_bgp_asn: 65100
          evpn_bgp_ip: 10.100.1.10  # public-safe: ok — synthetic relay BGP address
    cloud_workload:
      hosts: {}  # discovered or manually specified with evpn_bgp_ip
```

Global variables:

```yaml
---
evpn_aws_project_name: example-ega
evpn_aws_ssh_key_name: example-existing-key
evpn_aws_admin_cidrs:
  - 198.51.100.200/32
evpn_aws_infra_vpc_cidr: 10.100.0.0/16  # public-safe: ok — synthetic infra VPC
evpn_aws_workload_vpc_cidr: 10.200.0.0/16  # public-safe: ok — synthetic workload VPC
evpn_bgp_workload_asn: 65200
evpn_stretches:
  - vlan: 100
    name: applications
    subnet: 203.0.113.0/24
    onprem_gateway: 203.0.113.1
evpn_transport_type: aws_vpn
```
