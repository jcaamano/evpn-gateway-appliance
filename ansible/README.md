# EVPN Gateway Appliance — Ansible Collection

`network.evpn_gateway` configures a set of EVPN Gateway Appliance instances to
interconnect on-premises networks with OpenShift ClusterUserDefinedNetwork
(CUDN) networks in the cloud.

```text
On-premises networks                   OpenShift CUDN networks
          |                                       |
EVPN Gateway Appliance --------------- EVPN Gateway Appliance
     (on premises)                            (cloud)
```

EVPN Gateway Appliance is a companion to OpenShift that provides BGP EVPN
peering and VXLAN forwarding on fabrics that do not natively support EVPN.

## Supported platforms

- AWS (cloud).
- NSX (on premises).

## Features

- All-active EVPN multihoming.
- High availability for on-premises and cloud appliances.
- On-premises-to-cloud transports:
  - WireGuard.
  - AWS Site-to-Site VPN.
  - AWS Direct Connect.

## Before you begin

On-premises configuration requires running EVPN Gateway Appliance instances,
SSH access with privilege escalation, a VLAN trunk hosting the on-premises networks
and a separate transport uplink towards the cloud.

Cloud configuration requires EVPN Gateway Appliance instances with SSH access
and privilege escalation, and a cloud OpenShift cluster with
[route advertisements enabled](https://docs.redhat.com/en/documentation/openshift_container_platform/4.22/html/advanced_networking/bgp-evpn-for-user-defined-networks).
Their respective VPCs must be interconnected through an AWS Transit Gateway
(TGW) that provides the uplink toward the on-premises appliances.
The [AWS provisioning playbook](#provision-aws-infrastructure) illustrates this
AWS network layout.
A kubeconfig on the controller lets the collection discover OpenShift EVPN peers
and the workload MTU so you don't have to specify them in inventory.

See the OpenShift documentation for instructions on preparing the infrastructure
and deploying EVPN Gateway Appliance instances.
<!-- TODO: Add the appliance deployment documentation link when available. -->

## Install

Install this collection from Galaxy or your configured collection server:

```bash
ansible-galaxy collection install network.evpn_gateway
```

For Automation Hub or another Galaxy-compatible server,
[configure the server and authentication](https://docs.ansible.com/projects/ansible/latest/collections_guide/collections_installing.html#configuring-the-ansible-galaxy-client).

Alternatively, install from source, running from the repository root:

```bash
ansible-galaxy collection install ./ansible
```

To run this collection, the Ansible controller requires:

- **System:**
  - `wireguard-tools` (if using WireGuard tunnel transport)
- **Python:**
  - `ansible-core >= 2.16`
  - `awscli`
  - `boto3`
  - `botocore`
  - `netaddr >= 0.10.1`
  - `kubernetes`
- **Collections:**
  - `amazon.aws`
  - `ansible.posix`
  - `ansible.utils`
  - `containers.podman`
  - `kubernetes.core`

Install system requirements with the controller's system package manager.

Collection dependencies are installed automatically. Install Python dependencies
in the same Python environment that runs Ansible; activate its virtual environment
first if applicable. For the default collection path:

```bash
python3 -m pip install \
  -r ~/.ansible/collections/ansible_collections/network/evpn_gateway/requirements.txt \
  -r ~/.ansible/collections/ansible_collections/kubernetes/core/requirements.txt
```

For execution environments, [Ansible Builder installs these dependencies from collection metadata](https://docs.ansible.com/projects/builder/en/latest/collection_metadata.html).

## Usage and layout

The supplied playbooks are the intended and recommended way to use this
collection. They coordinate preflight validation, appliance configuration and
health checks.

The collection provides the following playbooks and supporting roles:

```text
.
├── playbooks/
│   ├── provision_aws.yml         Provision AWS infrastructure and update inventory
│   ├── validate_inventory.yml    Validate appliance inventory
│   ├── preflight.yml             Validates requirements against the appliances
│   ├── deploy.yml                Configure on-premises and cloud appliances
│   ├── health_check.yml          Check an existing deployment
│   ├── teardown.yml              Remove appliance configuration
│   └── teardown_aws.yml          Destroy provisioned AWS infrastructure
└── roles/
    ├── evpn_aws_infra/            Provision and tear down AWS resources
    ├── evpn_cloud_infra/          Configure cloud EVPN appliances
    ├── evpn_onprem_appliance/     Configure on-premises EVPN appliances
    ├── evpn_preflight/            Check shared prerequisites on appliances
    ├── evpn_frr/                  Reconcile FRR configuration
    └── evpn_monitoring/           Configure appliance monitoring
```

The collection's main playbook, `network.evpn_gateway.deploy`, configures the
on-premises and cloud appliances. It runs validation and preflight before
configuration and health checks afterward. With an installed collection, run it
by its collection-qualified name:

```bash
ansible-playbook -i inventory/ network.evpn_gateway.deploy

# Configuration limited to on-premises appliances
ansible-playbook -i inventory/ network.evpn_gateway.deploy --limit onprem
```

Inventory provides a global view of the deployment: on-premises and cloud EVPN
Gateway Appliance instances, OpenShift nodes and shared fabric settings. Using
`--limit` to deploy or check only on-premises or only cloud appliances does not
remove the need for a nearly complete inventory. Explicit OpenShift node entries
are not required when the controller can discover them using its kubeconfig.

Appliance configuration is idempotent and supports day-2 configuration changes
through subsequent runs with updated inventory.

The typical workflow is:

1. Prepare the on-premises and cloud infrastructure. For AWS, you can use the
   [optional provisioning playbook](#provision-aws-infrastructure).
2. Configure the appliances with `network.evpn_gateway.deploy`.

The collection also provides playbooks you can run independently:

- `network.evpn_gateway.validate_inventory` validates inventory statically and locally.
- `network.evpn_gateway.preflight` validates inventory and its prerequisites against the appliances.
- `network.evpn_gateway.health_check` checks the health of an existing deployment.

## Prepare inventory

Define the on-premises and cloud appliances and shared fabric settings in your
inventory. The commands below load the whole `inventory/` directory, so you can
keep the settings in one YAML file or split them across several files.

- `onprem` hosts list the on-premises appliances.
- `cloud_infra` hosts list the cloud appliances.
- `cloud_workload` hosts list the OpenShift cluster nodes. This group is optional
  when Ansible can discover the nodes. If you list nodes explicitly, set
  `evpn_bgp_ip` for each node. Ansible does not connect to these nodes over SSH.

The following sections show minimal inventory examples. For a more complete
example, including HA considerations, see the shipped
[inventory example](inventory/example.yml). For details on individual variables,
see `meta/argument_specs.yml` in the relevant [role directory](roles/).

### Common inventory settings

This example shows the inventory settings common to all transports for one
on-premises appliance, one cloud appliance, and one VLAN stretch.

```yaml
all:
  vars:
    evpn_bgp_workload_asn: 65200
    evpn_stretches:
      - vlan: 100
        name: applications
        subnet: 10.30.0.0/24
        onprem_gateway: 10.30.0.1
  children:
    onprem:
      hosts:
        appliance-a:
          ansible_host: 203.0.113.10
          ansible_user: example-admin
          evpn_bgp_ip: 10.20.0.10
          evpn_bgp_asn: 65044
          evpn_trunk_interface: enp2s0
    cloud_infra:
      hosts:
        infra-router:
          ansible_host: 198.51.100.20
          ansible_user: example-admin
          evpn_bgp_ip: 10.100.1.20
          evpn_bgp_asn: 65100
```

Use `ansible_host` and `ansible_user` for management access, and `evpn_bgp_ip`
and `evpn_bgp_asn` for each appliance's EVPN peering identity. Set the OpenShift
peers' shared ASN with `evpn_bgp_workload_asn`. On the on-premises appliance,
`evpn_trunk_interface` is the tagged interface that carries the VLANs in
`evpn_stretches`. The example omits `cloud_workload` so the collection discovers
OpenShift peers using the controller's kubeconfig.

The following sections show how those settings fit into AWS Site-to-Site VPN and
WireGuard deployments, along with the settings specific to each transport.

### AWS Site-to-Site VPN

With AWS Site-to-Site VPN, the on-premises appliance connects to an AWS transit
gateway (TGW) over two IPsec tunnels. The TGW routes traffic between the
on-premises appliance and the VPCs that host the cloud appliance and OpenShift
nodes:

```yaml
all:
  vars:
    evpn_aws_region: eu-west-1
    evpn_aws_project_name: example-ega
    evpn_aws_infra_vpc_cidr: 10.100.0.0/16
    evpn_aws_workload_vpc_cidr: 10.200.0.0/16
    evpn_transport_type: aws_vpn
    evpn_preflight_accept_internet_mode_limits: true
    evpn_preflight_workload_mtu: 1388
    evpn_bgp_workload_asn: 65200
    evpn_stretches:
      - vlan: 100
        name: applications
        subnet: 10.30.0.0/24
        onprem_gateway: 10.30.0.1
  children:
    onprem:
      hosts:
        appliance-a:
          ansible_host: 203.0.113.10
          ansible_user: example-admin
          evpn_aws_vpn_customer_gateway_ip: 203.0.113.10
          evpn_aws_vpn_tunnels:
            - inside_cidr: 169.254.10.0/30
            - inside_cidr: 169.254.11.0/30
          evpn_bgp_ip: 10.20.0.10
          evpn_bgp_asn: 65044
          evpn_trunk_interface: enp2s0
    cloud_infra:
      hosts:
        infra-router:
          ansible_host: 198.51.100.20
          ansible_user: example-admin
          evpn_bgp_ip: 10.100.1.20
          evpn_bgp_asn: 65100
```

- `evpn_aws_region` and `evpn_aws_project_name` identify the existing VPNs for
  AWS lookup and health checks. In that region, tag exactly one VPN per appliance
  with `Project: <project>` and `Name: <project>-vpn-<customer-gateway-ip>`.
- `evpn_aws_infra_vpc_cidr` and `evpn_aws_workload_vpc_cidr` identify the cloud
  networks the on-premises appliance reaches through the VPN.
- `evpn_preflight_accept_internet_mode_limits: true` acknowledges the transport
  limits. Set `evpn_preflight_workload_mtu` to the largest actual stretch IP MTU
  (at most 1388 bytes), or omit it to discover the MTU from OpenShift.
- Set `evpn_aws_vpn_customer_gateway_ip` to the on-premises appliance's public
  IPv4 address for IPsec, or to the NAT device's public IPv4 address if the
  appliance is behind NAT. In `evpn_aws_vpn_tunnels`, give the `inside_cidr` for
  each of the two tunnels.

`network.evpn_gateway.deploy` looks up missing VPN settings in AWS using
`evpn_aws_region` and `evpn_aws_project_name`. To skip this lookup, provide
`evpn_aws_vpn_bgp_asn` in inventory, along with the `outside_ip` and
Vault-encrypted `secret_preshared_key` for each tunnel on each on-premises
appliance:

```yaml
evpn_aws_vpn_bgp_asn: 64512
evpn_aws_vpn_tunnels:
  - inside_cidr: 169.254.10.0/30
    outside_ip: 203.0.113.100
    secret_preshared_key: "{{ vault_appliance_a_tunnel_1_psk }}"
  - inside_cidr: 169.254.11.0/30
    outside_ip: 203.0.113.101
    secret_preshared_key: "{{ vault_appliance_a_tunnel_2_psk }}"
```

### WireGuard

With WireGuard, the on-premises appliance connects directly to the cloud
appliance over an encrypted UDP tunnel. The cloud appliance forwards traffic
between the tunnel and the OpenShift nodes. This topology supports one appliance
on each side and is intended for development and testing.

```yaml
all:
  vars:
    evpn_aws_infra_vpc_cidr: 10.100.0.0/16
    evpn_aws_workload_vpc_cidr: 10.200.0.0/16
    evpn_transport_type: wireguard
    evpn_wireguard_port: 51820
    evpn_preflight_accept_internet_mode_limits: true
    evpn_preflight_workload_mtu: 1370
    evpn_bgp_workload_asn: 65200
    evpn_stretches:
      - vlan: 100
        name: applications
        subnet: 10.30.0.0/24
        onprem_gateway: 10.30.0.1
  children:
    onprem:
      hosts:
        appliance-a:
          ansible_host: 203.0.113.10
          ansible_user: example-admin
          evpn_bgp_ip: 192.168.70.10
          evpn_bgp_asn: 65044
          evpn_trunk_interface: enp2s0
          evpn_wireguard_tunnel_ip: 192.168.70.10/24
    cloud_infra:
      hosts:
        infra-router:
          ansible_host: 198.51.100.20
          ansible_user: example-admin
          evpn_bgp_ip: 10.100.1.10
          evpn_bgp_asn: 65100
          evpn_wireguard_tunnel_ip: 192.168.70.20/24
          evpn_wireguard_endpoint_ip: 198.51.100.20
```

The appliances establish their BGP session over WireGuard, so set the on-premises
appliance's `evpn_bgp_ip` to its inner tunnel address (`evpn_wireguard_tunnel_ip`
without the prefix). On the cloud appliance, `evpn_wireguard_tunnel_ip` is the
address it uses to peer with the on-premises appliance, and `evpn_bgp_ip` is the
address it uses to peer with the OpenShift nodes. The two inner tunnel addresses
must be distinct and in the same subnet.

Set `evpn_wireguard_endpoint_ip` to the cloud appliance's public IPv4 address,
which the on-premises appliance uses to reach the WireGuard UDP endpoint.

## Validate and deploy

`validate_inventory` performs static validation of the inventory locally, without
connecting to the appliances. `preflight` verifies the requested configuration
and its prerequisites against the current state of the appliances.

`deploy` runs both checks before configuring the appliances. You can also run
the checks separately for convenience:

```bash
ansible-playbook -i inventory/ network.evpn_gateway.validate_inventory
ansible-playbook -i inventory/ network.evpn_gateway.preflight
ansible-playbook -i inventory/ network.evpn_gateway.deploy
```

## Check an existing deployment

`health_check` checks the health of the cloud and on-premises appliances and
their EVPN connectivity. The `deploy` playbook runs health checks as its final
step, after configuring the appliances.

```bash
ansible-playbook -i inventory/ network.evpn_gateway.health_check
# Check only the on-premises appliances.
ansible-playbook -i inventory/ network.evpn_gateway.health_check --limit onprem
```

## Tear down

`teardown` removes the EVPN configuration from the cloud and on-premises
appliances. You can run it after a partial deployment to start over. Use your
deployment inventory to run it against the appliances you want to clean up:

```bash
ansible-playbook -i inventory/ network.evpn_gateway.teardown
# Remove configuration only from the on-premises appliances.
ansible-playbook -i inventory/ network.evpn_gateway.teardown --limit onprem
```

## Provision AWS infrastructure

The `network.evpn_gateway.provision_aws` playbook is a lab helper that
illustrates the AWS infrastructure requirements.
It is not intended for production deployments: it uses a single availability
zone and provisions only one cloud appliance, without high availability.

The playbook creates an infrastructure VPC and launches one EC2 instance there
for the cloud appliance. It also creates a workload VPC for the OpenShift cluster.
It configures routes through an AWS Transit Gateway (TGW) between the two VPCs
and from the workload VPC to each on-premises appliance's BGP IP (`evpn_bgp_ip`).

The playbook creates a security group for the cloud appliance. It allows traffic
from both VPC CIDRs and the on-premises appliances' BGP IPs, plus SSH from
`evpn_aws_admin_cidrs`. With `wireguard`, it also allows traffic on the WireGuard
UDP port from those CIDRs. With `aws_vpn`, it creates a separate two-tunnel AWS
Site-to-Site VPN connection on the TGW for each on-premises appliance.

The workload VPC has a public and a private subnet in the same availability zone.
The public subnet routes directly to the internet gateway, and the private subnet
reaches the internet through a NAT gateway. The playbook prints both subnet IDs.

The Ansible controller needs AWS credentials with the
[required permissions](roles/evpn_aws_infra/README.md#permissions).

Before running the playbook, add these settings to the inventory you prepared in
[Prepare inventory](#prepare-inventory):

```yaml
evpn_aws_project_name: example-ega
evpn_aws_admin_cidrs:
  - 198.51.100.200/32  # SSH controller's public source IP
  - 203.0.113.10/32    # On-premises appliance's WireGuard public source IP
evpn_aws_ssh_key_name: example-existing-key
evpn_aws_ami: ami-REPLACE_ME
evpn_aws_instance_type: t3.small
evpn_preflight_workload_mtu: 1388  # Example; use the MTU required by your workloads.
```

Use a unique project name, an existing EC2 SSH key pair and an AMI with the
EVPN Gateway Appliance runtime. The key pair and AMI must be in the target AWS
region. List the source CIDRs to allow in `evpn_aws_admin_cidrs`. When using
WireGuard, include the on-premises appliance's public source IP as well as the
SSH controller's source IP. Each CIDR allows SSH and, when enabled, WireGuard
traffic.

Run the playbook:

```bash
ansible-playbook -i inventory/ network.evpn_gateway.provision_aws
```

The playbook writes `ansible_host`, `evpn_bgp_ip`, and `evpn_wireguard_endpoint_ip`
for the `infra-router` host in the `cloud_infra` group to
`inventory/aws.generated.yml`. Do not override those values in other inventory
files. Use `-i inventory/` to load the generated file along with your inventory.

See the [AWS role argument spec](roles/evpn_aws_infra/meta/argument_specs.yml)
for additional provisioning options.

### Tear down AWS infrastructure

AWS provisioning is not idempotent. Before rerunning `provision_aws` for the
same project, run `teardown_aws` to remove resources from the previous run,
even if it did not complete.

`teardown_aws` selects resources by project tag. Before running it, verify that
the controller is using the correct AWS account and that `evpn_aws_region` and
`evpn_aws_project_name` match the deployment you want to remove:

```bash
ansible-playbook -i inventory/ network.evpn_gateway.teardown_aws
```

## Help and license

Report bugs in [OCPBUGS](https://redhat.atlassian.net/browse/OCPBUGS) under
`Networking / evpn-gateway-appliance`, request features in
[GitHub issues](https://github.com/openshift/evpn-gateway-appliance/issues), and
report vulnerabilities privately to [Red Hat Product Security](https://access.redhat.com/security/team/contact).
Licensed under Apache-2.0; see [LICENSE](LICENSE). Contributors follow the
[Ansible Code of Conduct](https://docs.ansible.com/ansible/latest/community/code_of_conduct.html).
