# evpn_onprem_appliance

Configures the on-prem side of the EVPN fabric: the transport endpoint, the
VLAN trunk interface, per-stretch VXLAN interfaces and bridges, and FRR
configured as the on-prem VTEP.

See [`meta/argument_specs.yml`](meta/argument_specs.yml) for the full input
schema (`tunnel`, `stretches`, `trunk_interface`, `infra_relay_host`, `bgp`,
`evpn_onprem_appliance_ipsec`, `infra_vpc_cidr`, `workload_vpc_cidr`, `ocp_pod_network_cidr`). The latter
three (plus `tunnel.network_cidr`) all default to the lab/dev values below if
left unset — only override them if your VPC/pod-network CIDRs differ.

## Input requirements

- Stretch VLANs, names and IPv4 subnets must be unique; VLANs must be 2-4094 and names non-empty.
  VNIs are derived as `10000 + vlan`. Use a network CIDR with prefix length at most 30 and an
  `onprem_gateway` inside it, excluding the network and broadcast addresses. Write the gateway
  without a prefix.
- The three BGP ASNs must be distinct and in 1-4294967295.
- `bgp.max_prefix` must be in 1-4294967295 (default `1000`).
- `tunnel.onprem_ip` must be an IPv4 address without a prefix inside `tunnel.network_cidr`
  (default `10.44.44.0/24`).
- WireGuard also requires `tunnel.cloud_ip`, a distinct IPv4 address without a prefix inside
  `tunnel.network_cidr`, and `tunnel.port` in 1-65535; other transports do not use them.

## AWS Site-to-Site VPN (`tunnel.type: ipsec`)

Two appliances form one multihoming pair with distinct VTEP addresses and `bgp.onprem_asn`
values, one shared ESI/LACP edge and shared anycast stretch gateways. Each has its own
customer gateway and two-tunnel VPN, advertising a distinct VTEP network inside the shared
`tunnel.network_cidr`; workload route targets import both appliance ASNs. The customer
underlay must also route between the pair's VTEPs; AWS underlay imports admit only VPC prefixes.
Every appliance's advertised VTEP network must also lie inside the shared provisioning `tunnel.network_cidr`
(the controller's inventory value, default `10.44.44.0/24`), which AWS routes to the VPNs.
Host-specific advertised networks must be disjoint; they do not replace that shared network.
This transport is not yet qualified for production (no MTU/MSS controls,
FIPS validation or hardening yet, including the egress filter and fail-closed boot below). Set `tunnel.onprem_ip` to the appliance VTEP address,
`tunnel.network_cidr` to the network advertised to AWS (default `10.44.44.0/24`, containing the VTEP),
`bgp.onprem_asn` to the customer gateway ASN, and `infra_relay_host` to the relay, which needs a
`private_ip` host variable. `tunnel.cloud_ip` and `tunnel.port` are WireGuard-only.

Supply `evpn_onprem_appliance_ipsec` (schema in [`meta/argument_specs.yml`](meta/argument_specs.yml)) from this
appliance's entry of the AWS role's `evpn_aws_infra_vpn` handoff, which `deploy.yml` does in memory, or from
Ansible Vault; never from plaintext inventory, since Ansible error excerpts can print neighbouring lines.
The only persistent key copy is `/etc/ipsec.d/ega-aws.secrets` (root, `0600`, no diffs); on bootc hosts,
earlier deployments keep their own `/etc` copy until pruned.

The IPsec replacement handler needs python3 3.11 or later (RHEL 10 ships 3.12).
IPsec needs Libreswan 5.0 or later (RHEL 10's; 4.x lacks `leftinterface-ip`). Non-bootc hosts get it
installed; bootc images must ship it with XFRM interface support (tested with 5.4.1), and `/etc/ipsec.conf` and
`/etc/ipsec.secrets` must include `/etc/ipsec.d`, as RHEL's do. The role runs
`ega-aws-1` and `ega-aws-2` as route-based tunnels on `ipsec1` and `ipsec2`, which it reserves, with eBGP to AWS
over each, advertising only `tunnel.network_cidr` and accepting only the two VPC prefixes; EVPN peers with the relay
from `tunnel.onprem_ip`. Other traffic the appliance sends to the VPCs takes the tunnel's 169.254 inside address as
its source, which AWS does not route back, so test reachability from the VTEP address (`ping -I <tunnel.onprem_ip>`).
When one tunnel fails, flows using it stop until BGP notices, up to the 30 s BGP hold time, and then move to
the other tunnel. All VXLAN traffic from the appliance to one remote VTEP takes the same tunnel, so the second
tunnel adds capacity only across several remote VTEPs.
Multihoming tracks both `ipsec1` and `ipsec2`, selected without a route probe before and after deploy.
The role's Libreswan Child SA up/down hook changes the corresponding XFRM link state, since an
XFRM interface alone does not track SA liveness. Before every pluto start, including crash recovery,
the service lowers any existing reserved links; new links start down and only the Child SA up hook raises them.
After Libreswan detects peer loss (DPD), loss
of both SAs makes FRR protodown the access Ethernet Segment; one surviving tunnel keeps it up.
This does not detect a forwarding failure while both SAs remain established.
A connection or key change replaces the tunnels one at a time, a down one first, and fails if a tunnel or its
BGP session is not back within 90 s; later deploys retry until a replacement succeeds. If
deploy reports that another replacement is still running when none is, an `ipsec` command it started is stuck
(for example on a stopped pluto) and holds the lock: restart `ipsec.service`, which briefly drops both tunnels,
check that `lslocks` no longer lists `/etc/ipsec.d/ega-aws.lock`, then rerun deploy. Do not delete the lock file
instead: a new file is a second lock, so two replacements could run at once.
Libreswan loads both tunnels' keys at once, so after a bad key change the other tunnel also fails at its next
re-authentication: correct the keys and redeploy promptly. While neither tunnel provides a route to a VPC,
policy rules drop traffic to both VPC prefixes, so a covering route cannot send it unencrypted. A route more
specific than a VPC prefix still wins, even with both tunnels up, and sends that traffic (VXLAN and EVPN BGP
included) unencrypted: install none, and keep DHCP classless static routes (option 121) off the uplink, until
an egress filter is added. The rules live on the VTEP's NetworkManager profile, so at boot they apply once NetworkManager
activates it, together with the VTEP address. Until then, appliance-originated traffic to the VPC prefixes could
leave unencrypted; VXLAN cannot, because the VTEP address does not exist yet. On real VM boots NetworkManager
installed the rules with or before the uplink's default route and no cleartext left, but that ordering is not
guaranteed (a fail-closed boot is not yet implemented). Changing a VPC prefix or `tunnel.onprem_ip` needs a teardown first, because nmstate keeps the old rules. FRR applies configuration
changes in place (`evpn_frr`); a new AWS inside address or ASN resets that tunnel's BGP session. Teardown
removes only the role's connections, keys and rules, plus any XFRM policies, states and interfaces (`ipsec1`,
`ipsec2`) left with the reserved if_id 1 or 2, even when pluto is stopped; it removes `ega-aws.conf` last, so a
rerun retries a failed removal, and leaves if_ids 1 and 2 alone on a host without that file. It leaves other Libreswan connections
running and the Libreswan service enabled; with no appliance connections it carries no traffic, so disable it if nothing else uses it. IPsec
assumes one relay.

The host needs reachability to both AWS endpoints on UDP 500 and 4500 (or ESP without NAT); the role
configures no host firewall. While AWS maintenance has one endpoint down, deploy's health checks fail until it
returns, and a deploy that changes the IPsec configuration fails after 90 s until both are up.

MTU budget (a limit, not enforced): AWS VPN tunnels carry at most 1446 bytes, or 1438 with
NAT-T and AES-GCM, and VXLAN adds 50, leaving a 1388-byte workload MTU behind NAT-T (1396
without; inner TCP MSS 1348 for IPv4, 1328 for IPv6, at 1388); AWS VPN does not support path MTU discovery
([VPN quotas](https://docs.aws.amazon.com/vpn/latest/s2svpn/vpn-limits.html)). There is no
MTU/MSS/DF control yet.

## Health checks

Use `tasks_from: health_check` to check an already configured appliance
without running deployment tasks. It checks the FRR container, a remote
VTEP for each stretch's VNI (`10000 + vlan`), and transport health: the relay
BGP session for non-IPsec transports, plus
WireGuard handshake presence when selected. With two appliances, it also
requires the local Ethernet Segment to be operationally up. It does not ping workloads.

For `tunnel.type: ipsec`, it requires both Libreswan Child SAs and both AWS
underlay BGP peers. `evpn_onprem_appliance_vpn_telemetry` (default true for
`ipsec`) also runs the AWS role's read-only `vpn_status` check on the controller,
using its AWS credentials. Set it false only in emulation; no AWS credentials
are copied to the appliance.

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
- This role configures WireGuard and IPsec endpoints; `direct-connect` selects an
  externally configured underlay.
- WireGuard and EVPN have no inbound/outbound route policy beyond a
  defensive EVPN `maximum-prefix`; IPsec underlay IPv4 has the VPC/VTEP prefix
  lists described above. See the comment at the top of
  `templates/frr-onprem-appliance.conf.j2`.
- One appliance in `onprem_appliances` uses single-link mode. Two appliances
  use all-active multihoming and require an upstream LACP-capable Ethernet
  Segment. The role creates a persistent NetworkManager bond profile.
- The fixed ESI allows one multihomed appliance pair per EVPN domain. A second
  pair would advertise the same ESI.

Both modes attach fixed-VNI VXLAN interfaces to the shared VLAN-aware bridge
as access ports. Each gateway SVI lives on the corresponding VLAN interface.
Multihoming adds the appliance bond and Ethernet Segment configuration and
uses the shared anycast SVI MAC.

With multihoming, the role works around an FRR bug: a MAC learned on the bond before its
Ethernet Segment attaches is advertised without the ESI. After every FRR container start
and every deploy, `/etc/ega/es-fdb-flush.sh` waits up to 30 seconds for the bond's local
ES. Only if a local MAC on the bond lacks the ESI does it flush the bond's non-permanent
FDB entries (including non-permanent static ones) once and log `ES_FDB_FLUSHED` with those
MACs. A flush can cause brief flooding or loss. Failures of the check are ignored. A
zebra-only restart inside the container is not covered; redeploy to repair it. Remove the
hook once the pinned FRR image has the fix.

The role manages the physical trunk's NetworkManager profile as
`ega-trunk-<nic>` in both modes. Applying the role can rename an active profile
on the selected NIC. Changing `trunk_interface` releases the previous trunk
if its device is still present and removes its saved profile if the device is gone.
Release detaches the trunk, renames its profile to the interface name, and
preserves settings such as MTU. Teardown releases the selected trunk in either
mode. In single-appliance mode, redeploying with no stretches
also releases the trunk, and an existing bond can serve as the selected trunk.
Multihoming requires at least one stretch.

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
