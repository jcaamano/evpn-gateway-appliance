# Ansible inventory schema

This table defines the inventory variables, their scopes and prototype mappings.
Reflect all schema changes here; add new variables with an empty prototype name.

```text
Scope  New name/path                    Prototype name/path
-----  -------------------------------  -------------------
h      ansible_connection               ansible_connection
h      ansible_host                     ansible_host
h      ansible_user                     ansible_user
a      evpn_aws_admin_cidr              evpn_aws_infra_admin_cidr
a      evpn_aws_allow_open_admin_cidr   evpn_aws_infra_allow_open_admin_cidr
a      evpn_aws_ami                     evpn_aws_infra_router_ami
a      evpn_aws_instance_type           evpn_aws_infra_router_instance_type
a      evpn_aws_project_name            evpn_aws_infra_project_name
a      evpn_aws_region                  evpn_aws_infra_aws_region
a      evpn_aws_ssh_key_name            evpn_aws_infra_ssh_key_name
g      evpn_aws_vpc_cidr                [evpn_aws_infra_infra_vpc_cidr, evpn_aws_infra_workload_vpc_cidr, infra_vpc_cidr, workload_vpc_cidr]
g      evpn_bgp_asn                     bgp.workload_asn
h      evpn_bgp_asn                     [bgp.infra_asn, bgp.onprem_asn]
h      evpn_bgp_ip                      private_ip
h      evpn_bgp_max_prefix              bgp.max_prefix
a      evpn_discovery_label_selector    frr_kubernetes_label
a      evpn_discovery_namespace         frr_kubernetes_namespace
h      evpn_monitoring_frr_exporter     monitoring.frr_exporter
h      evpn_monitoring_node_exporter    monitoring.node_exporter
a      evpn_stretches                   stretches
a      evpn_stretches[].gateway_ip      stretches[].onprem_gateway
a      evpn_stretches[].name            stretches[].name
a      evpn_stretches[].subnet          stretches[].subnet
a      evpn_stretches[].vlan            stretches[].vlan
h      evpn_transport_ip                [tunnel.cloud_ip, tunnel.onprem_ip]
a      evpn_transport_mtu_mode          tunnel.mtu_mode
a      evpn_transport_network_cidr      tunnel.network_cidr
a      evpn_transport_port              tunnel.port
a      evpn_transport_type              tunnel.type
h      evpn_trunk_interface             trunk_interface

a                                       infra_relay_host
a                                       ocp_pod_network_cidr
a                                       stretches[].cloud_gateway
```

## Prototype-to-new-name rationale

- `a` = all, `g` = group, `h` = host. Variables removed since the prototype are shown with scope and prototype name, but no new name.
- The `evpn_` prefix avoids collisions with other Ansible variables.
- Rename `tunnel` to `transport`, `frr_kubernetes_*` to `evpn_discovery_*`, `private_ip` to `evpn_bgp_ip`, and `onprem_gateway` to `gateway_ip` to describe purpose rather than location or implementation.
- Ansible replaces dictionaries rather than merging them by default. Flatten prototype dictionaries that mix scopes so host/group overrides do not require repeating unchanged fields; use the renamed dictionary names as prefixes. Keep same-scope stretch records together in `evpn_stretches`.
- Alternative: retain mixed-scope dictionaries and explicitly merge their values across scopes with `combine`; flattening avoids this extra merge logic.
- Collapse multiple prototype variables into one name by removing scope qualifiers: e.g. `bgp.onprem_asn` and `bgp.infra_asn` become host-scoped `evpn_bgp_asn`.
- `evpn_transport_port` is protocol-neutral, although only WireGuard currently consumes it.
- Keep `evpn_transport_mtu_mode`; its runtime implementation is pending.
- Remove `infra_relay_host`: infer the sole relay from inventory membership.
- Remove `ocp_pod_network_cidr`: default-network egress is SNATed to node IPs; CUDN/EVPN stretching does not require the default Pod CIDR.
- Remove `stretches[].cloud_gateway`: it belongs to workload simulation, not production configuration.

## Host group names

Use shorter names for the existing topology, without changing group membership:

| New group | Prototype group |
| --- | --- |
| `onprem` | `onprem_appliances` |
| `cloud` | `cloud_infra` |
| `cluster` | `cloud_workload` |

## Example inventory

Target schema, not yet implemented. Values are synthetic; omitted settings use defaults.
The empty `cluster` group uses Kubernetes peer discovery.

`inventory/hosts.yml`:

```yaml
---
all:
  children:
    onprem:
      hosts:
        appliance-a:
          ansible_host: 198.51.100.10
          evpn_bgp_asn: 65044
          evpn_transport_ip: 192.0.2.1
          evpn_trunk_interface: enp2s0
          evpn_monitoring_node_exporter: false
    cloud:
      vars:
        evpn_aws_vpc_cidr: 10.100.0.0/16  # public-safe: ok — synthetic infra VPC
      hosts:
        relay:
          ansible_host: 198.51.100.20
          evpn_bgp_asn: 65100
          evpn_bgp_ip: 10.100.1.10  # public-safe: ok — synthetic relay BGP address
          evpn_transport_ip: 192.0.2.2
    cluster:
      vars:
        evpn_bgp_asn: 65200
        evpn_aws_vpc_cidr: 10.200.0.0/16  # public-safe: ok — synthetic workload VPC
      hosts: {}  # discovered or manually specified with evpn_bgp_ip
```

`inventory/group_vars/all.yml`:

```yaml
---
evpn_aws_project_name: example-ega
evpn_aws_ssh_key_name: example-existing-key
evpn_aws_admin_cidr: 198.51.100.200/32
evpn_discovery_namespace: example-frr-k8s
evpn_stretches:
  - vlan: 100
    name: applications
    subnet: 203.0.113.0/24
    gateway_ip: 203.0.113.1
evpn_transport_type: direct-connect
evpn_transport_network_cidr: 192.0.2.0/24
```
