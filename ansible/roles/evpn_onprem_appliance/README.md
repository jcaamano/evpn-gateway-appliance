# evpn_onprem_appliance

Configures the on-prem side of the EVPN fabric: the transport endpoint, the
VLAN trunk interface, per-stretch VXLAN interfaces and bridges, and FRR
configured as the on-prem VTEP.

See [`meta/argument_specs.yml`](meta/argument_specs.yml) for the full input
schema (`tunnel`, `stretches`, `trunk_interface`, `infra_relay_host`, `bgp`,
`infra_vpc_cidr`, `workload_vpc_cidr`, `ocp_pod_network_cidr`). The latter
three (plus `tunnel.network_cidr`) all default to the lab/dev values below if
left unset — only override them if your VPC/pod-network CIDRs differ.

## Input requirements

- Stretch VLANs, names and IPv4 subnets must be unique; VLANs must be 2-4094 and names non-empty.
  VNIs are derived as `10000 + vlan`. Use a network CIDR with prefix length at most 30 and an
  `onprem_gateway` inside it, excluding the network and broadcast addresses. Write the gateway
  without a prefix.
- The three BGP ASNs must be distinct and in 1-4294967295.
- `bgp.max_prefix` must be in 1-4294967295 (default `1000`).
- `tunnel.onprem_ip` and `tunnel.cloud_ip` must be distinct IPv4 addresses without prefixes,
  both inside `tunnel.network_cidr` (default `10.44.44.0/24`).
- WireGuard requires `tunnel.port` in 1-65535; other transports do not use it.

## Health checks

Use `tasks_from: health_check` to check an already configured appliance
without running deployment tasks. It checks the FRR container, the relay
BGP session, a remote VTEP for each stretch's VNI (`10000 + vlan`), and
WireGuard handshake presence when selected. With two appliances, it also
requires the local Ethernet Segment to be operationally up. It does not ping workloads.

Health checks share the complete `main` argument spec: supply the normal
appliance deployment inputs, including `infra_relay_host`, `trunk_interface`,
`bgp`, and the complete `tunnel` and `stretches` dictionaries, even where the
checks consume only a subset. See the `health_check` entry in
[`meta/argument_specs.yml`](meta/argument_specs.yml).

The public `network.evpn_gateway.health_check` playbook runs these checks
against `onprem_appliances` and the relay checks against `cloud_infra`.

## Known limitations (tracked, not fixed by this role)

- The on-prem networking (nmstate, `tasks/nm_networking.yml`) is exercised by
  the Molecule lane against a veth stand-in trunk; it is not yet validated
  against actual hardware or a real tagged customer trunk (source-audit.md).
- The role provisions WireGuard. With `ipsec` or `direct-connect`, the environment
  must already provide the routed underlay. The WireGuard mode is single-appliance.
- The FRR templates set no inbound/outbound route policy beyond a
  defensive `maximum-prefix`; see the comment at the top of
  `templates/frr-onprem-appliance.conf.j2`.
- One appliance in `onprem_appliances` uses single-link mode. Two appliances
  use all-active multihoming and require an upstream LACP-capable Ethernet
  Segment. The role creates persistent NetworkManager bond and member profiles.
- The fixed ESI allows one multihomed appliance pair per EVPN domain. A second
  pair would advertise the same ESI.

Both modes attach fixed-VNI VXLAN interfaces to the shared VLAN-aware bridge
as access ports. Each gateway SVI lives on the corresponding VLAN interface.
Multihoming adds the appliance bond and Ethernet Segment configuration and
uses the shared anycast SVI MAC.

## Example

```yaml
- hosts: onprem_appliances
  become: true
  roles:
    - evpn_onprem_appliance
  vars:
    infra_relay_host: infra-router
    tunnel:
      type: wireguard
      port: 51820
      onprem_ip: 10.44.44.1
      cloud_ip: 10.44.44.2
      # network_cidr: 10.44.44.0/24   # optional; defaults shown
    bgp:
      onprem_asn: 65044
      infra_asn: 65100
      workload_asn: 65200
    stretches:
      - vlan: 100
        name: production
        subnet: 10.42.1.0/24
        onprem_gateway: 10.42.1.1
        cloud_gateway: 10.42.1.2
    trunk_interface: trunk0
```

For two appliances in `onprem_appliances`, set `trunk_interface` to the
physical edge-facing port on each host. The role creates a single-member
`trunk-bond1` with the ES system MAC `02:65:67:61:00:01` and discriminator 1,
yielding ESI `03:02:65:67:61:00:01:00:00:01`. The anycast SVI MAC is
`02:00:5e:00:00:01`. FRR breaks DF ties using the VTEP address.

Use direct-connect with a unique `tunnel.onprem_ip` and `bgp.onprem_asn` on
each host. The role discovers the uplink from the route to `tunnel.cloud_ip`.
The relay derives the appliance neighbors from inventory and enables BFD.
