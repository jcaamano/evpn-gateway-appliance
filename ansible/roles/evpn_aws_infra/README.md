# evpn_aws_infra

Provisions the AWS side of the EVPN fabric: infra and workload VPCs, a
Transit Gateway connecting them, and one EC2 instance for the cloud appliance
with its security group. `tasks/teardown.yml` removes the provisioned resources.

See [`meta/argument_specs.yml`](meta/argument_specs.yml) for the full input
schema.

## AWS Site-to-Site VPN (`evpn_transport_type: aws_vpn`)

Two appliances form one Ethernet Segment pair with distinct VTEP addresses and customer
gateway ASNs (`evpn_bgp_asn`), a shared LACP edge and shared anycast stretch gateways.
Advertise each appliance's `evpn_bgp_ip/32`;
the workload imports both appliance ASNs. Real AWS multihoming forwarding remains unqualified.
Creates, per on-premises appliance, a customer gateway and a dynamic-routing VPN connection with two
tunnels on the role's Transit Gateway (TGW). AWS terminates IPsec; the cloud
appliance receives no UDP 500/4500 rules. WireGuard ingress and the routes through
the infra EC2 instance apply only to WireGuard.

| Input (from each `onprem` host's inventory variables) | Default | Contract for `aws_vpn` |
| --- | --- | --- |
| `evpn_aws_vpn_customer_gateway_ip` | Required | On-premises static public IPv4 address; validated before any AWS resource is created. |
| `evpn_bgp_asn` | Required | Customer gateway BGP ASN. Keep it distinct from the TGW ASN and any VPC Route Server ASN reachable through the TGW, or BGP drops the routes as AS-path loops; preflight also rejects AWS's reserved 7224, 9059, 10124 and 17943. |
| `evpn_aws_vpn_bgp_asn` (under `onprem`) | Read from AWS | Shared TGW Amazon-side ASN; the handoff supplies it when omitted. Provisioning retains AWS's default (`64512`). |
| `evpn_aws_vpn_tunnels[].inside_cidr` | Required | Exactly two distinct canonical /30 networks in `169.254.0.0/16`, excluding AWS reserved ranges. Each host supplies its complete list. |

AWS generates both PSKs (32 alphanumeric characters by default). Keys are handled with `no_log`, kept in memory, and never
written to files by the role.
Keep AWS CLI client-side history disabled: `cli_history=enabled` records
request/response bodies, including keys.

Both tunnels pin the IKEv2 AES256-GCM-16/SHA2-256/DH14 profile and the lifetimes, rekey and DPD options in
[`tasks/vpn.yml`](tasks/vpn.yml), and provisioning reads them back.

Each host in `onprem` gets its own customer gateway and VPN connection,
tagged `Project: <project>` and `Name: <project>-cgw-<ip>` or `<project>-vpn-<ip>`, where
`<ip>` is its customer gateway IP. The `onprem` group and each host's VPN inputs are required;
preflight requires distinct customer gateway IPs and inside networks across appliances
(AWS requires inside networks unique per TGW). Each customer gateway uses a project-specific device name to prevent AWS deduplicating gateways across
projects with the same IP and ASN ([CLI behavior](https://docs.aws.amazon.com/cli/latest/reference/ec2/create-customer-gateway.html)).
Rerunning IPsec provisioning with any project VPN present fails at preflight before anything is created.
Provisioning creates new VPCs and a TGW on every run, so after any failed run, run teardown_aws.yml first. Adding or removing an appliance needs teardown_aws.yml and
a new provisioning run: deploy fails when the project's VPNs don't match the appliances.

The fresh TGW's defaults associate and propagate the VPN attachments to its default route table.
Both VPC route tables send each appliance's `evpn_bgp_ip/32` through the TGW;
security groups admit those same prefixes. Each on-premises
appliance advertises its own `/32` over BGP; `available` means AWS
provisioning completed, not that IKE/BGP sessions are up.

Each VPN connection and its public IPv4 addresses bill hourly whether or not tunnels come up, so run
`ansible-playbook playbooks/teardown_aws.yml` after a failed or abandoned run.

## Read-only VPN handoff (`tasks_from: vpn_handoff`)

Reads the existing **available** VPNs tagged `Project: <project>` and
`Name: <project>-vpn-<ip>`, and their TGW's Amazon-side ASN. A missing, duplicate
or extra VPN (matched by that Name tag), or a customer gateway whose ASN differs from the inputs, fails
before building the handoff.
This entry point creates no AWS resources; set `evpn_aws_region`,
`evpn_aws_project_name` and each appliance's customer gateway IP and ASN to the
provisioned values, and run it on localhost with `connection: local` and `become: false`. The
`deploy.yml` playbook reads this handoff only when an `aws_vpn` appliance's
`evpn_aws_vpn_tunnels` records lack endpoints or keys, or `evpn_aws_vpn_bgp_asn` is unset.
It verifies the live inside CIDRs and any configured TGW ASN against inventory, supplies the actual TGW ASN,
matches tunnels by `inside_cidr`, and fills `outside_ip` and
`secret_preshared_key` without replacing explicitly supplied fields. Complete Ansible Vault records
skip AWS lookup. The secret `evpn_aws_infra_vpn` fact remains keyed by customer gateway IP;
each entry contains `customer_gateway_ip` and `tunnels`. The handoff is kept in memory with `no_log`,
never written to inventory or another controller file. Never debug or cache it.

## Read-only VPN status (`tasks_from: vpn_status`)

Requires exactly one available VPN named `<project>-vpn-<ip>` per appliance, with 2×N `VgwTelemetry`
endpoints `UP` across N appliances. It retries for up to
five minutes, then fails with the tunnel states. Module results containing tunnel options and customer gateway
configuration are protected with `no_log`; checks print only per-tunnel states.

For the health integration (`evpn_onprem_appliance` checks AWS telemetry by default for `aws_vpn`), see
[`evpn_onprem_appliance` health checks](../evpn_onprem_appliance/README.md#health-checks).

## Permissions

The preflight, handoff, telemetry and teardown run on the controller with `amazon.aws`, boto3/botocore and AWS
credentials; the handoff and teardown also need the AWS CLI. IPsec provisioning adds `ec2:CreateCustomerGateway`,
`ec2:CreateVpnConnection` and `ec2:CreateTags` on those two resource types, first used after the VPCs and TGW
exist. It and the controller tasks need `ec2:DescribeVpnConnections` (provisioning, handoff, telemetry and teardown),
`ec2:DescribeTransitGateways` (handoff), `ec2:DescribeCustomerGateways` (provisioning, handoff and teardown),
and, for teardown with every transport, `ec2:DeleteVpnConnection`, `ec2:DescribeTransitGatewayAttachments` and
`ec2:DeleteCustomerGateway`.

The workload VPC also needs `ec2:CreateRouteTable`, `ec2:AssociateRouteTable`,
`ec2:AllocateAddress`, `ec2:CreateNatGateway`, `ec2:DescribeNatGateways`, and tagging
permissions for the new resources. Teardown needs `ec2:DeleteNatGateway`,
`ec2:DescribeAddresses`, `ec2:ReleaseAddress`, and `ec2:DeleteRouteTable`.

## Required: `evpn_aws_admin_cidrs`

No safe default exists for admin-plane ingress (source-audit.md §1). List the
IPv4 CIDRs to allow for SSH and, when enabled, WireGuard:

```yaml
evpn_aws_admin_cidrs:
  - 198.51.100.200/32
  - 203.0.113.10/32
```

Set `evpn_aws_allow_open_admin_cidr: true` with an empty list only for a disposable
lab — never in CI.

## Inputs and returned facts

Inputs use the shared `evpn_aws_` and `evpn_transport_` names. The role returns
`_evpn_aws_infra_public_ip` and `_evpn_aws_infra_private_ip` for the cloud appliance.

## Known limitations (tracked, not fixed by this role)

- Uses `aws` CLI calls instead of `amazon.aws` modules for provisioning (Python 3.14
  compatibility was the prototype's rationale); `tasks/teardown.yml` mostly
  uses `amazon.aws` modules (VPN teardown uses the CLI for TGW attachments and customer
  gateways), so the two paths are inconsistent today.
- VPN supports TGW only; a VGW would need provisioning, routing and handoff changes.
