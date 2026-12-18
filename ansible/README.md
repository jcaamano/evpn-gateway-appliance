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

The optional AWS provisioning playbook creates EC2 instances for EVPN Gateway
Appliance, VPCs and the required AWS networking.
It requires controller AWS credentials with the
[required permissions](roles/evpn_aws_infra/README.md#permissions), an appliance
AMI and an EC2 SSH key pair in the target region.

Cloud configuration requires EVPN Gateway Appliance instances with SSH access
and privilege escalation, and a cloud OpenShift cluster with
[route advertisements enabled](https://docs.redhat.com/en/documentation/openshift_container_platform/4.22/html/advanced_networking/bgp-evpn-for-user-defined-networks).
It expects AWS networking and connectivity equivalent to that set up by the
optional AWS provisioning playbook; existing infrastructure can be used instead.
The controller needs `KUBECONFIG` with read access to frr-k8s pods, the cluster
Network configuration and ClusterUserDefinedNetwork resources.

See the OpenShift documentation for instructions on deploying EVPN Gateway
Appliance instances.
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
│   ├── validate_inventory.yml    Validate appliance and relay inventory
│   ├── preflight.yml             Validate inputs and check transport readiness
│   ├── deploy.yml                Configure cloud relays and on-premises appliances
│   ├── health_check.yml          Check an existing deployment
│   ├── teardown.yml              Remove appliance and relay configuration
│   └── teardown_aws.yml          Destroy provisioned AWS infrastructure
└── roles/
    ├── evpn_aws_infra/            Provision and tear down AWS resources
    ├── evpn_cloud_infra/          Configure cloud EVPN relays
    ├── evpn_onprem_appliance/     Configure on-premises EVPN appliances
    ├── evpn_preflight/            Check shared transport constraints
    ├── evpn_frr/                  Reconcile FRR configuration
    └── evpn_monitoring/           Configure appliance monitoring
```

Inventory provides a global view of the deployment: on-premises and cloud EVPN
Gateway Appliance instances, OpenShift nodes and shared fabric settings. Using
`--limit` to deploy or check only on-premises or only cloud appliances does not
remove the need for a nearly complete inventory. Explicit OpenShift node entries
are not required when the controller can discover them using the kubeconfig
specified by the `KUBECONFIG` environment variable.

The typical workflow is:

1. Inventory preparation.
2. AWS infrastructure provisioning, if needed.
3. Appliance configuration with `network.evpn_gateway.deploy`, which includes
   preflight validation and health checks.

Appliance configuration is idempotent and supports day-2 configuration changes
through subsequent runs with updated inventory.

With an installed collection, playbooks are run by their collection-qualified
name:

```bash
ansible-playbook -i inventory/hosts.yml network.evpn_gateway.deploy

# Configuration limited to on-premises appliances
ansible-playbook -i inventory/hosts.yml network.evpn_gateway.deploy --limit onprem
```

## Prepare inventory

The following examples run from the source checkout's `ansible/` directory.

Replace the sample addresses, names and stretches with your deployment's values,
and choose `evpn_transport_type: aws_vpn` or `wireguard`. The examples below use
AWS VPN; apply the [WireGuard settings](#wireguard) for that transport instead.
Keep inventory and credentials private.

Use this layout so provisioning cannot discard durable settings:

```text
inventory/
├── hosts.yml
├── group_vars/
│   ├── all.yml                 # shared fabric, AWS and preflight settings
│   └── onprem.yml              # shared TGW ASN, only when supplied explicitly
└── host_vars/
    ├── appliance-a.yml         # appliance identity, access, trunk and VPN inputs
    └── infra-router.yml        # relay identity and access
```

The group names are fixed: `onprem` contains one appliance or one two-appliance
pair, `cloud_infra` exactly one relay, and `cloud_workload` the OpenShift VTEP
peers. Workload hosts are peer metadata only; Ansible does not SSH to them.
For existing infrastructure, `inventory/hosts.yml` can be:

```yaml
all:
  children:
    onprem:
      hosts:
        appliance-a:
          ansible_host: 192.0.2.10
    cloud_infra:
      hosts:
        infra-router:
          ansible_host: 198.51.100.20
    cloud_workload:
      hosts:
        worker-a:
          evpn_bgp_ip: 10.200.1.10  # public-safe: ok — synthetic workload VTEP
```

For new AWS provisioning, start with only the `onprem` hosts; the playbook
generates the relay entry and an empty `cloud_workload` group. To retain explicit
workload peers across inventory generation, put their group/host records in a
separate inventory file and pass both files with `-i` on subsequent commands.
Alternatively, an empty `cloud_workload` group discovers running frr-k8s pods on
each deploy/health-check run using the controller's kubeconfig. Check
`evpn_bgp_workload_namespace` (default `openshift-frr-k8s`) and
`evpn_bgp_workload_label` (default `app=frr-k8s`). Discovery is not needed for input
validation.

Set shared inputs in `inventory/group_vars/all.yml`:

```yaml
evpn_transport_type: aws_vpn
evpn_aws_region: eu-west-1
evpn_aws_project_name: example-ega
evpn_aws_infra_vpc_cidr: 10.100.0.0/16     # public-safe: ok — synthetic infra VPC
evpn_aws_workload_vpc_cidr: 10.200.0.0/16  # public-safe: ok — synthetic workload VPC
evpn_bgp_workload_asn: 65200
evpn_preflight_accept_internet_mode_limits: true
evpn_preflight_workload_mtu: 1388
evpn_stretches:
  - vlan: 100
    name: applications
    subnet: 203.0.113.0/24
    onprem_gateway: 203.0.113.1

# Required when provisioning new AWS infrastructure:
evpn_aws_admin_cidr: 198.51.100.200/32
evpn_aws_ssh_key_name: example-existing-key
```

Use the actual VPC CIDRs and a unique project name. Scope `evpn_aws_admin_cidr`
to the required SSH sources and, for WireGuard provisioning, the appliance's
outer source IP; do not enable open admin ingress.
`evpn_preflight_accept_internet_mode_limits: true` explicitly accepts internet
latency/loss and packet-size limits.
The MTU above is a declaration, not configuration. Set it to the largest actual
stretch IP MTU (576 up to the transport limit), or use `0` for cluster discovery.
Configure CUDNs and on-premises VLANs to at most **1370 bytes** for WireGuard or
**1388 bytes** for AWS VPN. See the [appliance transport constraints](roles/evpn_onprem_appliance/README.md#aws-site-to-site-vpn-evpn_transport_type-aws_vpn)
for routing requirements.
Keep these settings under `all` so provisioning's localhost play sees them too.

Set `inventory/host_vars/appliance-a.yml`:

```yaml
ansible_user: example-admin
evpn_bgp_ip: 192.0.2.1
evpn_bgp_asn: 65044
evpn_trunk_interface: enp2s0
evpn_aws_vpn_customer_gateway_ip: 198.51.100.10
evpn_aws_vpn_tunnels:
  - inside_cidr: 169.254.10.0/30  # public-safe: ok — synthetic VPN tunnel network
  - inside_cidr: 169.254.11.0/30  # public-safe: ok — synthetic VPN tunnel network
```

Set `inventory/host_vars/infra-router.yml`:

```yaml
ansible_user: ec2-user
evpn_bgp_ip: 10.100.1.10  # public-safe: ok — synthetic relay private address
evpn_bgp_asn: 65100
```

For new provisioning, omit the relay's `evpn_bgp_ip` here and use the private
address generated in `hosts.yml`; a host-vars override must match the actual
relay. `ansible_host` is management only. Keep appliance/relay `evpn_bgp_ip` and
`evpn_bgp_asn` host-scoped, with distinct addresses and ASNs; the workload ASN
must differ from all of them. Each appliance's `evpn_bgp_ip` is also its VTEP
address and is advertised to AWS as a `/32`.

With AWS VPN, each appliance supplies its complete two-tunnel list. Inside CIDRs
must be canonical, non-reserved `/30`s in `169.254.0.0/16`, unique across the TGW. For two
appliances, use distinct VTEP addresses, ASNs and customer gateway public IPs,
with four distinct inside CIDRs. Connect both physical access ports to one shared
L2 Ethernet Segment through LACP and use the same stretches/anycast gateways;
the customer underlay must also route between their VTEPs. Only one pair per
EVPN domain is supported.

### WireGuard

Use one appliance, omit its `evpn_aws_vpn_*` inputs, and apply these settings to
the inventory above:

| File | Setting | Example value |
| --- | --- | --- |
| `group_vars/all.yml` | `evpn_transport_type` | `wireguard` |
| `group_vars/all.yml` | `evpn_wireguard_port` | `51820` |
| `group_vars/all.yml` | `evpn_preflight_workload_mtu` | `1370` |
| `host_vars/appliance-a.yml` | `evpn_wireguard_tunnel_ip` | `192.0.2.1/24` |
| `host_vars/infra-router.yml` | `evpn_wireguard_tunnel_ip` | `192.0.2.2/24` |
| `host_vars/infra-router.yml` | `evpn_wireguard_endpoint_ip` | `198.51.100.20` |

Tunnel addresses must be distinct and in the same subnet. The appliance's
`evpn_bgp_ip` must equal its tunnel address without the prefix; the relay keeps
its private `evpn_bgp_ip`. Set the relay's outer endpoint explicitly:
`ansible_host` remains management-only.

Deployment generates/reuses controller keys at
`{{ playbook_dir }}/../.wg-keys/keys.yml` (`ansible/.wg-keys/keys.yml` in the
checkout). Keep that location writable and private, and reuse the cache on
subsequent runs. Use the commands below; skip the AWS VPN handoff.

## Prepare AWS infrastructure and VPN handoff

Choose one infrastructure path, then use the deployment sequence below.

### Provision new resources

Confirm the AWS account, region, project name and existing EC2 SSH key pair;
make its private key available to SSH. Provisioning creates two VPCs, a TGW,
router instances and routes/security groups. With `aws_vpn`, it also creates one
two-tunnel VPN per appliance:

`provision_aws.yml` currently requires the source checkout's inventory template,
which is not packaged in the collection. It writes `inventory/hosts.yml` in that
checkout.

```bash
ansible-playbook -i inventory/hosts.yml playbooks/provision_aws.yml
```

**Provisioning is not rerunnable:** it creates new VPCs and a TGW on each run.
After a failed/abandoned run, clean up with `teardown_aws.yml` before retrying;
VPN connections and public IPv4 addresses incur charges even with tunnels down.
To change transport or appliance membership, tear down the deployment and AWS
resources before provisioning again. For AWS VPN, the new TGW uses AWS ASN
**64512**: leave `evpn_aws_vpn_bgp_asn` unset, or set it to 64512 under `onprem`.

The generated `hosts.yml` preserves appliance `ansible_host`,
`ansible_connection` and `evpn_trunk_interface`, not all input variables; keep
SSH users, BGP/VPN inputs and other durable configuration in host/group vars.
It resets workload peers to discovery and creates a legacy workload router that
deployment does not configure. You must arrange OpenShift placement/connectivity
separately; for an existing cluster's VPCs, use the existing-infrastructure path.
The default AMI lookup selects the latest CentOS Stream 10, not an EGA image.
Select a suitable runtime with `evpn_aws_ami`, or prepare the relay's required
EGA runtime before deployment; provisioning alone does not satisfy the
managed-host prerequisites.

### Use existing infrastructure

Skip `provision_aws.yml`. Supply the relay's management/private addresses and
actual VPC CIDRs in inventory. Ensure TGW/VPC attachment routing and security
rules carry traffic bidirectionally between each appliance's VTEP `/32`, the
relay and workload VTEPs.

For WireGuard, route the appliance VTEP `/32` through the relay, disable EC2
source/destination checks on the forwarding relay, and allow its UDP endpoint
port. Skip the AWS VPN handoff below.

For AWS VPN, each appliance needs an existing dynamic-routing,
two-tunnel TGW VPN matching its public IP, customer gateway ASN and inside CIDRs.
Use the [AWS role's tunnel profile](roles/evpn_aws_infra/README.md#aws-site-to-site-vpn-evpn_transport_type-aws_vpn)
and [appliance transport requirements](roles/evpn_onprem_appliance/README.md#aws-site-to-site-vpn-evpn_transport_type-aws_vpn).
Existing TGWs may use a custom ASN: discovery reads the actual value; do not
substitute 64512. Customer gateway ASNs must differ from the TGW and any reachable
VPC Route Server ASN; avoid AWS-reserved ASNs.

### Supply or discover the VPN handoff

For `aws_vpn`, `deploy.yml` needs the TGW ASN and each tunnel's `outside_ip` and
`secret_preshared_key` before changing any host. Choose either:

- **AWS discovery:** leave the TGW ASN or endpoints/keys unset. Deployment reads
  the existing available VPNs and TGW on the controller, matches tunnels by
  `inside_cidr`, and fills missing values in memory without replacing explicit
  fields. Set the correct region/project and tag exactly one VPN per appliance
  with `Project: <project>` and `Name: <project>-vpn-<customer-gateway-ip>`.
  Extra or missing project VPNs, or mismatched gateway ASNs/CIDRs, fail the handoff.
- **Explicit handoff:** set the actual shared `evpn_aws_vpn_bgp_asn` in
  `inventory/group_vars/onprem.yml` and supply each appliance's complete
  two-record `evpn_aws_vpn_tunnels` list, including `inside_cidr`, `outside_ip`
  and `secret_preshared_key`, through Ansible Vault. Encrypt the host-vars file
  or its secret values; add `--ask-vault-pass` or your `--vault-id` options to
  every command that loads it. A complete handoff skips AWS handoff discovery.

Never put plaintext keys in inventory, debug the handoff or enable fact caching
for secret values. The AWS handoff is not written to generated inventory.
Normal health checks still use AWS telemetry (`evpn_aws_vpn_health_check: true`
by default), so retain controller AWS read access and the matching VPN tags even
with an explicit handoff. See [VPN handoff and status](roles/evpn_aws_infra/README.md#read-only-vpn-handoff-tasks_from-vpn_handoff).

## Validate and deploy

Use the same complete inventory and Vault options for every command. Add any
separate workload-peer inventory with another `-i`. Before deployment, verify
SSH host keys and access to the relay/appliances, and complete OpenShift-side
peering and workload-network configuration.

```bash
# Inventory-only validation: no managed-host connections or cluster discovery.
ansible-playbook -i inventory/hosts.yml playbooks/validate_inventory.yml
# Read-only readiness checks: validation, transport MTU/acknowledgment, appliance preflight.
ansible-playbook -i inventory/hosts.yml playbooks/preflight.yml
# Configure relay, then appliances; wait for convergence and run health checks.
ansible-playbook -i inventory/hosts.yml playbooks/deploy.yml
```

For AWS VPN, input validation and preflight accept tunnel inside CIDRs without
endpoints or keys; deployment resolves and validates the complete handoff afterward.
Preflight only queries the cluster when MTU discovery is selected. It does not
prove VPN connectivity. Deployment repeats preflight before configuring either
side and can be rerun to reconcile configuration; this does **not** make AWS
provisioning rerunnable. Changing an appliance VTEP address or VPC CIDR requires
`teardown.yml` with the old inventory before redeploying with new values.
`--limit` narrows validation and configuration, not the required peer metadata.

## Check an existing deployment

```bash
ansible-playbook -i inventory/hosts.yml playbooks/health_check.yml
# Optional: check just one side, retaining all peer metadata in inventory.
ansible-playbook -i inventory/hosts.yml playbooks/health_check.yml --limit onprem
```

The playbook runs the relay and appliance roles' `health_check` entry points
without changing managed-host configuration. Reuse full deployment inputs;
there is no reduced health-only contract. Empty workload inventory triggers peer
discovery even in appliance-only checks.

Checks cover FRR/BGP/EVPN, remote VTEPs per VNI and multihoming Ethernet Segment
readiness. Transport checks require WireGuard handshakes, or both IPsec Child
SAs/underlay BGP peers and AWS tunnel telemetry. Both AWS VPN tunnels must be
healthy, so AWS endpoint maintenance can fail checks while the other tunnel
carries traffic. Appliances also record 20-ping loss/RTT
to each workload VTEP; no peers or total loss to any peer fails. These probes
do not prove workload reachability, full-size MTU behavior or tenant isolation;
verify application traffic separately. See the [relay](roles/evpn_cloud_infra/README.md#health-checks)
and [appliance](roles/evpn_onprem_appliance/README.md#health-checks) checks.
Deployment also enables available image exporters by default; see
[monitoring](roles/evpn_monitoring/README.md) for host-scoped switches and scraping limits.

## Tear down

Keep the old inventory and credentials until cleanup completes. First remove
host configuration while the hosts are still reachable:

```bash
ansible-playbook -i inventory/hosts.yml playbooks/teardown.yml
```

This repeatable cleanup removes appliance-owned networking (including the IPsec
VTEP and its policy rules), tunnels and current keys, and returns FRR to minimal
configuration while leaving its service running. It does not change OpenShift,
monitoring, installed packages/images, host-wide forwarding settings or AWS
resources. Older bootc deployments may retain their own `/etc` copies of keys;
prune retired deployments separately. WireGuard's controller key cache is
retained; remove it separately when retiring the deployment.

Only for AWS resources you intend to destroy, confirm the controller's AWS
account, `evpn_aws_region` and `evpn_aws_project_name`, then run:

```bash
ansible-playbook -i inventory/hosts.yml playbooks/teardown_aws.yml
```

**Irreversible:** AWS teardown selects resources by project tags, not just by
inventory hosts. Never reuse a project name for resources outside this deployment
or run this against shared infrastructure. It destroys matching VPNs, router
instances, TGW, security groups and VPC infrastructure. Use it to clean up partial
provisioning as well; do not abandon billed resources after a failure.

## Help and license

Report bugs in [OCPBUGS](https://redhat.atlassian.net/browse/OCPBUGS) under
`Networking / evpn-gateway-appliance`, request features in
[GitHub issues](https://github.com/openshift/evpn-gateway-appliance/issues), and
report vulnerabilities privately to [Red Hat Product Security](https://access.redhat.com/security/team/contact).
Licensed under Apache-2.0; see [LICENSE](LICENSE). Contributors follow the
[Ansible Code of Conduct](https://docs.ansible.com/ansible/latest/community/code_of_conduct.html).
