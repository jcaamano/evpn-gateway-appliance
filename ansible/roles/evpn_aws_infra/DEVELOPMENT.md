# AWS infrastructure development notes

## Provisioning and cleanup

Provisioning uses `aws` CLI calls instead of `amazon.aws` modules (Python 3.14
compatibility was the prototype's rationale). Teardown mostly uses `amazon.aws`
modules; VPN teardown uses the CLI for TGW attachments and customer gateways.

The role returns `_evpn_aws_infra_public_ip` and `_evpn_aws_infra_private_ip`
for the cloud appliance.

## AWS Site-to-Site VPN

Each host in `onprem` gets its own customer gateway and VPN connection,
tagged `Project: <project>` and `Name: <project>-cgw-<ip>` or `<project>-vpn-<ip>`,
where `<ip>` is its customer gateway IP. Each customer gateway uses a
project-specific device name to prevent AWS deduplicating gateways across
projects with the same IP and ASN
([CLI behavior](https://docs.aws.amazon.com/cli/latest/reference/ec2/create-customer-gateway.html)).
Rerunning IPsec provisioning with any project VPN present fails at preflight
before anything is created.

The fresh TGW's defaults associate and propagate the VPN attachments to its
default route table. Both VPC route tables send each appliance's `evpn_bgp_ip/32`
through the TGW; security groups admit those same prefixes. AWS terminates
IPsec; the cloud appliance receives no UDP 500/4500 rules. VPN supports TGW
only; a VGW would need provisioning, routing, and handoff changes. Real AWS
multihoming forwarding remains unqualified.

AWS generates both preshared keys. Both tunnels pin the IKEv2
AES256-GCM-16/SHA2-256/DH14 profile and the lifetimes, rekey, and DPD options in
[`tasks/vpn.yml`](tasks/vpn.yml), and provisioning reads them back.
Keep AWS CLI client-side history disabled: `cli_history=enabled` records
request and response bodies, including keys.

## VPN handoff and telemetry

`deploy` calls `vpn_handoff` when the AWS-side ASN, tunnel endpoint addresses,
or preshared keys are missing. Each appliance must have exactly one available
VPN named `<project>-vpn-<customer-gateway-ip>`, tagged with the project.
The handoff verifies the customer gateway ASN and tunnel inside networks
against inventory.

The handoff matches tunnels by `inside_cidr` and fills `outside_ip` and
`secret_preshared_key` without replacing explicitly supplied fields. A complete
handoff in inventory skips the AWS lookup. The secret `evpn_aws_infra_vpn` fact
is keyed by customer gateway IP; each entry contains `customer_gateway_ip`,
`aws_bgp_asn`, and `tunnels`. The handoff is kept in memory with `no_log`, never
written to inventory or another controller file. Never debug or cache it.

The on-premises health check calls `vpn_status` to look for two `VgwTelemetry`
endpoints `UP` per provisioned VPN in aggregate. It retries for up to five
minutes, then fails with the tunnel states. Module results containing tunnel
options and customer gateway configuration are protected with `no_log`; checks
print only tunnel states.
