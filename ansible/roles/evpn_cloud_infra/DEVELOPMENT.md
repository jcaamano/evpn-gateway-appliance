# Cloud appliance development notes

These notes preserve implementation details from the former role README.

## Peering and transport

The relay preserves VTEP IPs end-to-end via `attribute-unchanged next-hop`.

For `evpn_transport_type: aws_vpn`, AWS terminates the VPN: the relay peers only
in `l2vpn evpn` with each `onprem` host's `evpn_bgp_ip`, and VXLAN goes directly
between VTEPs through the TGW.

For WireGuard, appliance-facing BGP uses the tunnel address; workload-facing
BGP uses `evpn_bgp_ip`. Each stretch's IPv4 network CIDR is used in the
WireGuard peer's `AllowedIPs`. Per-stretch VLANs, names and gateways are not
required by this role.

With two relays, each relay peers with its workload peers over multihop BFD,
sourcing the sessions from `evpn_bgp_ip` via the routed underlay. Configure BFD
on each workload peer too, and allow UDP port 4784 between the relay and
workload peers.

The relay reads the BGP peer address and ASN from each host in `onprem` and
enables BFD for multihoming. Include peer metadata in inventory even when only
deploying the relay; workload discovery is not needed for input validation.

This role also owns `tasks/wireguard_keys.yml`, shared with
`evpn_onprem_appliance` via `include_role`, rather than a hardcoded path.
WireGuard key generation/loading only runs for `evpn_transport_type: wireguard`;
every task touching key material sets `no_log: true`.

## Health checks

The role checks received EVPN prefixes from the appliance and — when
`evpn_health_check_workload` is true (default false) — every workload peer.
It also checks for the absence of VXLAN interfaces.

Health checks share the complete `main` argument spec: supply the normal relay
deployment inputs even where the checks consume only a subset. See the
`health_check` entry in [`meta/argument_specs.yml`](meta/argument_specs.yml).

## Route policy

The relay re-advertises every EVPN route from each peer with no
route-map/prefix-list/route-target filtering beyond a defensive
`maximum-prefix`; see `templates/frr-infra-relay.conf.j2`.
