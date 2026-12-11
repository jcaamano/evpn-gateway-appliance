# evpn_cloud_infra

Configures the cloud-side EVPN relay: terminates WireGuard from the
  on-prem appliance (with `aws_vpn`, the AWS VPN ends at the TGW instead) and
configures FRR as a route relay (not a VTEP) between the on-prem appliance
and the workload-side VTEPs, preserving VTEP IPs end-to-end via
`attribute-unchanged next-hop`.

For `evpn_transport_type: aws_vpn`, AWS terminates the VPN: the relay peers only in `l2vpn evpn` with each
`onprem` host's `evpn_bgp_ip`, and VXLAN goes directly between VTEPs through the TGW.

This role also owns `tasks/wireguard_keys.yml`, shared with
`evpn_onprem_appliance` via `include_role` (not a hardcoded path — see that
role's comment for why).

See [`meta/argument_specs.yml`](meta/argument_specs.yml) for the full input
schema (`evpn_transport_type`, `evpn_bgp_asn`, `evpn_bgp_workload_asn`, `evpn_stretches`).

## Workload-side peering

The relay peers with every host in the `cloud_workload` inventory group,
reading `evpn_bgp_ip` from each host's vars and shared `evpn_bgp_workload_asn` from the role
input. Record the peers manually in the inventory, or leave the group empty
and let the role discover them: `evpn_bgp_workload_namespace` and
`evpn_bgp_workload_label` must then be set, and the role reads running frr-k8s
pods on the Ansible controller into `cloud_workload`.

## Requirements

- Set `evpn_bgp_ip` to the relay's private IPv4 address without a prefix.
- Each appliance's `evpn_bgp_ip` must be an IPv4 address without a prefix. The three BGP ASNs must be
  distinct and in 1-4294967295.
- `evpn_bgp_max_prefix` must be in 1-4294967295 (default `1000`).
- For WireGuard, set a distinct IPv4 `evpn_wireguard_tunnel_ip` including its interface prefix
  and `evpn_wireguard_port` in 1-65535. Appliance-facing BGP uses that tunnel address;
  workload-facing BGP uses `evpn_bgp_ip`. Supply each stretch's IPv4 network CIDR
  in `evpn_stretches[].subnet`, matching the on-prem/workload stretch list. Per-stretch VLANs, names
  and gateways are not required by this role.

- The relay reads the BGP peer address and ASN from each host in
  `onprem` and enables BFD for multihoming. Include peer metadata in inventory
  even when only deploying the relay; workload discovery is not needed for input validation.

## Known limitations (tracked, not fixed by this role)

- The relay re-advertises every EVPN route from each peer with no
  route-map/prefix-list/route-target filtering beyond a defensive
  `maximum-prefix`; see `templates/frr-infra-relay.conf.j2`.
- WireGuard key generation/loading (`tasks/wireguard_keys.yml`) only runs
  for `evpn_transport_type: wireguard`; every task touching key material sets
  `no_log: true`.
