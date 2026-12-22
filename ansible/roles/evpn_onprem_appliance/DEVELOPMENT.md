# On-premises appliance development notes

These notes preserve implementation details from the former role README.

## Preflight checks

Use `tasks_from: preflight` to run the multihoming uplink checks without
changing host configuration. It shares `main`'s complete argument specification
(required fields, types and choices), but does not run the semantic assertions in
`validate`. Run `tasks_from: validate` separately for those checks.
For a pair of appliances, IPsec selects its reserved `ipsec1` and `ipsec2` interfaces;
other transports query the appliance's route to each EVPN peer from `evpn_bgp_ip`
and require an uplink distinct from the physical access port. A single appliance
has no uplink checks.

`playbooks/preflight.yml` calls this entry point only for selected appliances,
after importing `validate_inventory.yml` and running the shared transport checks,
and before either relay or appliance configuration. `main` calls `validate` first,
then `preflight`, so direct role users retain the same protection. A full deploy
therefore checks the uplink twice; no cached result or skip flag bypasses the second
check. Non-IPsec multihoming checks need access to the appliance; no facts are gathered.

## AWS Site-to-Site VPN

### Handoff and host requirements

`deploy.yml` fetches missing `outside_ip` and `secret_preshared_key` fields and
`evpn_aws_vpn_bgp_asn` from AWS in memory, matching tunnels by CIDR, or accepts
explicit records from Ansible Vault. Never put keys in plaintext inventory, since
Ansible error excerpts can print neighbouring lines. The only persistent key copy
on the appliance is `/etc/ipsec.d/ega-aws.secrets` (root, `0600`, no diffs); on bootc
hosts, earlier deployments keep their own `/etc` copy until pruned.

The IPsec replacement handler needs Python 3.11 or later (RHEL 10 ships 3.12).
IPsec needs Libreswan 5.0 or later (RHEL 10's; 4.x lacks `leftinterface-ip`). Non-bootc
hosts get it installed; bootc images must ship it with XFRM interface support (tested
with 5.4.1), and `/etc/ipsec.conf` and `/etc/ipsec.secrets` must include `/etc/ipsec.d`,
as RHEL's do. The host needs reachability to both AWS endpoints on UDP 500 and 4500
(or ESP without NAT); the role configures no host firewall.

### Routing and failure detection

Each on-premises appliance has its own customer gateway and two-tunnel VPN,
advertising its `evpn_bgp_ip/32`. Provisioning derives AWS routes and
security-group prefixes from each appliance's `evpn_bgp_ip/32`.

The role runs `ega-aws-1` and `ega-aws-2` as route-based tunnels on `ipsec1` and
`ipsec2`, which it reserves, with eBGP to AWS over each, advertising only
`evpn_bgp_ip/32` and accepting only the two VPC prefixes; EVPN peers with the relay
from `evpn_bgp_ip`. Other traffic the appliance sends to the VPCs takes the tunnel's
169.254 inside address as its source, which AWS does not route back, so test
reachability from the VTEP address (`ping -I <evpn_bgp_ip>`).

When one tunnel fails, flows using it stop until BGP notices, up to the 30 s BGP
hold time, and then move to the other tunnel. All VXLAN traffic from the appliance
to one remote VTEP takes the same tunnel, so the second tunnel adds capacity only
across several remote VTEPs.

Multihoming tracks both `ipsec1` and `ipsec2`, selected without a route probe before
and after deploy. The role's Libreswan Child SA up/down hook changes the corresponding
XFRM link state, since an XFRM interface alone does not track SA liveness. Before
every pluto start, including crash recovery, the service lowers any existing reserved
links; new links start down and only the Child SA up hook raises them. After Libreswan
detects peer loss (DPD), loss of both SAs makes FRR protodown the access Ethernet Segment;
one surviving tunnel keeps it up. This does not detect a forwarding failure while
both SAs remain established.

While neither tunnel provides a route to a VPC, policy rules drop traffic to both VPC
prefixes, so a covering route cannot send it unencrypted. A route more specific than a
VPC prefix still wins, even with both tunnels up, and sends that traffic (VXLAN and
EVPN BGP included) unencrypted: install none, and keep DHCP classless static routes
(option 121) off the uplink, until an egress filter is added. The rules live on the VTEP's
NetworkManager profile, so at boot they apply once NetworkManager activates it, together
with the VTEP address. Until then, appliance-originated traffic to the VPC prefixes could
leave unencrypted; VXLAN cannot, because the VTEP address does not exist yet. On real VM
boots NetworkManager installed the rules with or before the uplink's default route and no
cleartext left, but that ordering is not guaranteed (a fail-closed boot is not yet
implemented).

### Replacement and teardown

A connection or key change replaces the tunnels one at a time, a down one first, and
fails if a tunnel or its BGP session is not back within 90 s; later deploys retry until a
replacement succeeds. If deploy reports that another replacement is still running when
none is, an `ipsec` command it started is stuck (for example on a stopped pluto) and holds
the lock: restart `ipsec.service`, which briefly drops both tunnels, check that `lslocks`
no longer lists `/etc/ipsec.d/ega-aws.lock`, then rerun deploy. Do not delete the lock file
instead: a new file is a second lock, so two replacements could run at once.

Libreswan loads both tunnels' keys at once. While AWS maintenance has one endpoint down,
deploy's health checks fail until it returns, and a deploy that changes the IPsec
configuration fails after 90 s until both are up. FRR applies configuration changes in
place (`evpn_frr`); a new AWS inside address or ASN resets that tunnel's BGP session.

Changing a VPC prefix or `evpn_bgp_ip` needs a teardown first, because nmstate keeps the
old rules. Teardown removes only the role's connections, keys and rules, plus any XFRM
policies, states and interfaces (`ipsec1`, `ipsec2`) left with the reserved if_id 1 or 2,
even when pluto is stopped; it removes `ega-aws.conf` last, so a rerun retries a failed
removal, and leaves if_ids 1 and 2 alone on a host without that file. It leaves other
Libreswan connections running and the Libreswan service enabled; with no appliance
connections it carries no traffic, so disable it if nothing else uses it.

### MTU budget

AWS VPN tunnels carry at most 1446 bytes, or 1438 with NAT-T and AES-GCM, and VXLAN adds
50, leaving a 1388-byte workload MTU behind NAT-T (1396 without; inner TCP MSS 1348 for
IPv4, 1328 for IPv6, at 1388); AWS VPN does not support path MTU discovery
([VPN quotas](https://docs.aws.amazon.com/vpn/latest/s2svpn/vpn-limits.html)). There is no
MTU/MSS/DF control yet.

## Health checks

When `evpn_health_check_workload` is true (default false), the role checks for
a remote VTEP for each stretch's VNI (`10000 + vlan`).

For WireGuard and IPsec, the role reports loss and average RTT over 20 pings from
`evpn_bgp_ip` to each `cloud_workload` peer's `evpn_bgp_ip`, and keeps the results under
`evpn_health_check_baseline` in the run's statistics (`set_stats`, AAP job artifacts),
keyed by appliance and VTEP. Total loss to any peer, or no peer to measure, fails;
partial loss and RTT are reported only. These are VTEP probes, not workload or full-size
MTU tests. In appliance-only runs, an empty `cloud_workload` group is populated through
the relay role's controller-side frr-k8s discovery, using the controller's kubeconfig.
Supply peers in inventory to avoid discovery.

For `evpn_transport_type: aws_vpn`, the role requires both Libreswan Child SAs and both
AWS underlay BGP peers. `evpn_aws_vpn_health_check` (default true for `aws_vpn`) also runs
the AWS role's read-only `vpn_status` check on the controller, using its AWS credentials.
No AWS credentials are copied to the appliance.

Health checks share the complete `main` argument spec, even where the checks consume
only a subset. See the `health_check` entry in
[`meta/argument_specs.yml`](meta/argument_specs.yml).

## Linux networking and multihoming

Both modes attach fixed-VNI VXLAN interfaces to the shared VLAN-aware bridge as access
ports. Each gateway SVI lives on the corresponding VLAN interface. Multihoming adds the
appliance bond and Ethernet Segment configuration and uses the shared anycast SVI MAC.

For two appliances in `onprem`, the role creates a single-member `trunk-bond1` with the
ES system MAC `02:65:67:61:00:01` and discriminator 1, yielding ESI
`03:02:65:67:61:00:01:00:00:01`. The anycast SVI MAC is `02:00:5e:00:00:01`. FRR breaks
DF ties using the VTEP address.

The fixed ESI allows one multihomed appliance pair per EVPN domain. A second
pair would advertise the same ESI.

With multihoming, the role works around an FRR bug: a MAC learned on the bond before its
Ethernet Segment attaches is advertised without the ESI. After every FRR container start
and every deploy, `/etc/ega/es-fdb-flush.sh` waits up to 30 seconds for the bond's local
ES. Only if a local MAC on the bond lacks the ESI does it flush the bond's non-permanent
FDB entries (including non-permanent static ones) once and log `ES_FDB_FLUSHED` with those
MACs. A flush can cause brief flooding or loss. Failures of the check are ignored. A
zebra-only restart inside the container is not covered; redeploy to repair it. Remove the
hook once the pinned FRR image has the fix.

The role manages the physical trunk's NetworkManager profile as `ega-trunk-<nic>` in
both modes. Applying the role can rename an active profile on the selected NIC. Changing
`evpn_trunk_interface` releases the previous trunk if its device is still present and removes
its saved profile if the device is gone. Release detaches the trunk, renames its profile to
the interface name, and preserves settings such as MTU. Teardown releases the selected trunk
in either mode and uses the normal networking reconcile with no `evpn_stretches`. It also
removes saved trunk profiles for missing NICs and the IPsec VTEP and its routing rules.
In single-appliance mode, redeploying with no `evpn_stretches` also releases the trunk,
and an existing bond can serve as the selected trunk. Multihoming requires at least one stretch.

The on-prem networking (`tasks/nm_networking.yml`) is exercised by the Molecule lane
against a veth stand-in trunk; it is not yet validated against actual hardware or a real
tagged customer trunk.

## Route policy

WireGuard and EVPN have no inbound/outbound route policy beyond a defensive EVPN
`maximum-prefix`; IPsec underlay IPv4 has the VPC/VTEP prefix lists described above.
See the comment at the top of `templates/frr-onprem-appliance.conf.j2`.
