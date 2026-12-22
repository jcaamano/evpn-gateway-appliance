# evpn_aws_infra

Provisions AWS infrastructure for the cloud EVPN Gateway Appliance and an
OpenShift workload network in a single availability zone.

## Requirements and inputs

See the [role argument spec](meta/argument_specs.yml) for inputs and defaults.

Define the on-premises appliances in `onprem`. The role uses each appliance's
`evpn_bgp_ip` to configure AWS routes and security group rules. With `aws_vpn`,
it also uses each appliance's customer gateway address, BGP ASN, and tunnel
inside networks. Use the same region and project name for provisioning,
deployment, health checks, and cleanup.

## Entry points

| Entry point | Used by playbooks |
| --- | --- |
| [`main`](#main) | `provision_aws` |
| [`teardown`](#teardown) | `teardown_aws` |

### `main`

Creates the infrastructure and workload VPCs, a Transit Gateway (TGW), and
the cloud appliance's EC2 instance and security group. The workload VPC has
public and private subnets; the private subnet uses a NAT gateway for internet
access. The playbook writes the cloud appliance's addresses to generated
inventory.

With `wireguard`, the role opens WireGuard ingress and routes on-premises traffic
through the cloud appliance. With `aws_vpn`, it creates a customer gateway and
a two-tunnel Site-to-Site VPN on the TGW for each on-premises appliance. An AWS
VPN in the `available` state has been provisioned; tunnel health is checked
separately.

Provisioning is not idempotent. Run `teardown_aws` before retrying a failed run
or changing which appliances the project provisions VPNs for.

### `teardown`

Removes the AWS resources selected by project tag in the configured region,
including resources left by a partial provisioning run. It runs independently
of appliance teardown and does not need a working appliance connection.

## Permissions

AWS operations use the controller's credentials.

- **Infrastructure read:** `ec2:DescribeAddresses`, `ec2:DescribeInstances`,
  `ec2:DescribeInternetGateways`, `ec2:DescribeNatGateways`,
  `ec2:DescribeRouteTables`, `ec2:DescribeSecurityGroups`, `ec2:DescribeSubnets`,
  `ec2:DescribeTransitGateways`, `ec2:DescribeTransitGatewayVpcAttachments`,
  and `ec2:DescribeVpcs`. AMI auto-discovery also needs `ec2:DescribeImages`.
- **Infrastructure provisioning:** `ec2:AllocateAddress`,
  `ec2:AssociateRouteTable`, `ec2:AttachInternetGateway`,
  `ec2:AuthorizeSecurityGroupIngress`, `ec2:CreateInternetGateway`,
  `ec2:CreateNatGateway`, `ec2:CreateRoute`, `ec2:CreateRouteTable`,
  `ec2:CreateSecurityGroup`, `ec2:CreateSubnet`, `ec2:CreateTags`,
  `ec2:CreateTransitGateway`, `ec2:CreateTransitGatewayVpcAttachment`,
  `ec2:CreateVpc`, `ec2:ModifyInstanceAttribute`, `ec2:ModifySubnetAttribute`,
  `ec2:ModifyVpcAttribute`, and `ec2:RunInstances`. WireGuard also needs
  `ec2:DescribeTransitGatewayRouteTables` and `ec2:CreateTransitGatewayRoute`.
  If the [TGW service-linked role](https://docs.aws.amazon.com/vpc/latest/tgw/service-linked-roles.html)
  does not exist, the first VPC attachment also needs `iam:CreateServiceLinkedRole`
  for `transitgateway.amazonaws.com`.
- **Infrastructure teardown:** `ec2:DeleteInternetGateway`,
  `ec2:DeleteNatGateway`, `ec2:DeleteRouteTable`, `ec2:DeleteSecurityGroup`,
  `ec2:DeleteSubnet`, `ec2:DeleteTransitGateway`,
  `ec2:DeleteTransitGatewayVpcAttachment`, `ec2:DeleteVpc`,
  `ec2:DetachInternetGateway`, `ec2:DisassociateRouteTable`,
  `ec2:ReleaseAddress`, and `ec2:TerminateInstances`.
- **AWS VPN read:** `ec2:DescribeVpnConnections` for VPN provisioning,
  handoff, telemetry, and teardown; `ec2:DescribeCustomerGateways` for
  provisioning, handoff, and teardown; `ec2:DescribeTransitGateways` for
  handoff; and `ec2:DescribeTransitGatewayAttachments` to wait for deleted VPN
  attachments during teardown.
- **AWS VPN write:** `ec2:CreateCustomerGateway`, `ec2:CreateVpnConnection`, and
  `ec2:CreateTags` on those resources when provisioning with AWS VPN;
  `ec2:DeleteVpnConnection` and `ec2:DeleteCustomerGateway` for cleanup with
  `teardown_aws`. The teardown playbook checks for and removes project VPNs and
  customer gateways regardless of transport.
