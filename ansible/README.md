# EVPN Gateway Appliance — Ansible Collection

Deploys and configures the EVPN Gateway Appliance (EGA) fabric: the on-prem
appliance, the AWS infra/workload relays, and the BGP EVPN sessions
connecting them, using FRR over WireGuard (development/test only) or an AWS
Site-to-Site IPsec VPN with on-prem Libreswan (`evpn_transport_type: aws_vpn`, not yet qualified).

Collection FQCN: `network.evpn_gateway`.

## Status

This collection is derived from an internal prototype and is intended for
**lab/dev/test use**. See "Known limitations" below and each role's README
for open items before broader use.

## Layout

```text
galaxy.yml, meta/runtime.yml        Collection identity and metadata
requirements.txt, bindep.txt        Control-node Python / system dependencies
LICENSE                             Apache-2.0
meta/execution-environment.yml      Execution-environment dependency pointers
roles/
├── evpn_onprem_appliance/          On-prem: VLAN trunk, VXLAN, FRR VTEP + health checks
├── evpn_cloud_infra/               Infra VPC: WireGuard server, FRR relay + health checks
├── evpn_aws_infra/                 AWS provisioning (VPCs, TGW, EC2, security groups)
├── evpn_preflight/                 Shared read-only transport checks
├── evpn_frr/                       Shared FRR configuration reconciliation
└── evpn_monitoring/                frr-metrics + node_exporter
playbooks/
├── deploy.yml                      Deploy the relay and the on-prem appliance
├── validate_inventory.yml          Check appliance and relay inventory for deployment
├── health_check.yml                Validation only
├── preflight.yml                   Read-only transport checks (deploy.yml runs them first)
├── provision_aws.yml               Provision AWS infra, update inventory
├── teardown.yml                    Remove appliance/relay/VTEP configuration
└── teardown_aws.yml                Destroy AWS infrastructure (irreversible)
inventory/
└── hosts.yml.j2                    Sample inventory template (real hosts.yml is generated, gitignored)
tools/
└── check-collection-tarball.sh     CI: assert the built tarball ships only approved paths
```

`inventory/` and `ansible.cfg` are excluded from the published collection
tarball (`galaxy.yml`'s `build_ignore`) — they're here for the "run
straight from a source checkout" workflow below, not for the installed
collection.

## Installation

To install a published version from Red Hat Automation Hub, configure its
server URL and token in a private Ansible configuration file outside the
checkout. Set `[galaxy] server_list` to contain only that authenticated Hub
server; see [Configuring the ansible-galaxy client](https://docs.ansible.com/projects/ansible/latest/collections_guide/collections_installing.html#configuring-the-ansible-galaxy-client).
Select that file explicitly:

```bash
ANSIBLE_CONFIG=/path/to/private/ansible.cfg \
  ansible-galaxy collection install network.evpn_gateway
```

For source-checkout use, follow Quick start below. `provision_aws.yml` requires
its unshipped `inventory/` template.

## Prerequisites (control node)

The machine running these playbooks needs:

- **ansible-core** — declared minimum 2.16 (`meta/runtime.yml`); CI tests 2.21 on
  Python 3.12 (`Dockerfile.ci`).
- **Collections** — the Quick start command installs this collection and resolves
  `galaxy.yml`'s dependencies from Hub: ansible.utils >=6.0.2, ansible.posix, amazon.aws >=9.0.0,
  containers.podman, kubernetes.core.
- **Python** — 3.12 is the current CI-tested controller baseline. A supported
  ansible-core/Python/AAP matrix remains to be defined. Install `boto3`/`botocore`
  for the amazon.aws modules, `awscli` for `evpn_aws_infra`'s `aws ec2` calls and
  `netaddr` for the ansible.utils IP filters: `pip install -r requirements.txt`.
- **System** — `wireguard-tools` (the WireGuard key pair is generated on the
  control node); see `bindep.txt`.
- **AWS** — credentials available in your environment for
  `provision_aws.yml`/`teardown_aws.yml`, e.g.
  `source <(aws configure export-credentials --format env)` with AWS CLI v2 (the `awscli`
  that `requirements.txt` installs is v1, so run it outside that environment).
  Provisioning runs locally without Ansible privilege escalation, using the
  controller account's credential provider chain.
  IPsec deploy/health checks also need AWS read access unless the handoff is supplied and telemetry disabled;
  see [VPN handoff and status](roles/evpn_aws_infra/README.md#read-only-vpn-handoff-tasks_from-vpn_handoff).
- **SSH** — the EC2 key pair named by `evpn_aws_ssh_key_name` must exist in AWS, with
  its private key available to your environment (e.g. loaded into ssh-agent).
- **Kubernetes** — a kubeconfig on the controller, plus
  `evpn_bgp_workload_namespace` and `evpn_bgp_workload_label`: when the
  `cloud_workload` inventory group is empty, the cloud infra role reads
  running frr-k8s pods from the cluster to populate it.

(When building an execution environment, ansible-builder reads the Python and
system dependencies from `requirements.txt`, `bindep.txt` and
`meta/execution-environment.yml`.)

## Quick start (from a source checkout)

```bash
cd ansible
ANSIBLE_CONFIG=/path/to/private/ansible.cfg \
  ansible-galaxy collection install .
# Provisioning stops until an appliance is listed under onprem. Also set
# evpn_aws_admin_cidr and evpn_preflight_accept_internet_mode_limits: true
# in inventory/group_vars/all.yml (see Required variables below).
cat > inventory/hosts.yml <<'EOF'
all:
  children:
    onprem:
      hosts:
        appliance-a:
          ansible_host: 192.0.2.10 # the appliance's management address
EOF
# Provision AWS infra and generate the inventory (run at least once):
ansible-playbook playbooks/provision_aws.yml
# (or hand-edit inventory/hosts.yml from inventory/hosts.yml.j2)
# Note: this still provisions the legacy workload router, which the native
# deploy does not configure (making it opt-in is a follow-up); discovery
# reaches the OCP cluster over the connectivity your environment provides.
# The cloud infra role discovers OCP frr-k8s peers, then deploys the relay and appliance:
ansible-playbook playbooks/deploy.yml
ansible-playbook playbooks/health_check.yml
```

For the AWS Site-to-Site VPN, set `evpn_transport_type: aws_vpn` and
each appliance's `evpn_aws_vpn_customer_gateway_ip` (its static public IPv4
address), `evpn_bgp_asn`, and two `evpn_aws_vpn_tunnels[].inside_cidr` records
before provisioning, then run the same playbooks. To tear down, run
`teardown.yml` before `teardown_aws.yml`. Provisioning is not rerunnable, so to
change transport, tear down and provision again.
Two appliances form one multihoming Ethernet Segment pair: distinct VTEP addresses and
`evpn_bgp_asn` values, a shared ESI and anycast gateways, and one shared edge L2 through LACP.
Each retains its own customer gateway and VPN connection (two tunnels); advertise each
`evpn_bgp_ip/32`. The workload imports every appliance ASN. Before provisioning,
list each appliance under `onprem` in `inventory/hosts.yml`.
Keep per-host settings in `inventory/host_vars/<host>.yml`; provisioning preserves only
`ansible_host`, `ansible_connection` and `evpn_trunk_interface`.
`ansible_host` is management only; WireGuard uses an explicit relay `evpn_wireguard_endpoint_ip`.

## Teardown

Use the deployment inventory to remove the appliance and relay configuration:

```bash
ansible-playbook network.evpn_gateway.teardown -i /path/to/inventory
# From a source checkout: ansible-playbook playbooks/teardown.yml
```

Teardown returns FRR to a minimal configuration while leaving its service enabled
and running. It stops and disables any deployment WireGuard tunnel, removes any appliance-owned
AWS IPsec (Libreswan) connections and their configuration, and removes appliance-owned networking. Monitoring is unchanged.
Teardown is safe to repeat or run after a partial deployment. It does not change
the OCP workload peers. Standalone dev/test VTEPs are managed separately by the
test collection's teardown playbook.

AWS resources, installed packages, embedded images, host-wide IP-forwarding
settings and the controller's `.wg-keys/keys.yml` cache are retained. Delete cached
keys separately if retiring the deployment; `teardown_aws.yml` destroys the AWS
resources.

## Health checks

Deployment ends by running `health_check.yml`, which calls the relay and
appliance roles' `health_check` task entry points. To check an existing fabric
without deploying or changing managed-host configuration, run it separately:

```bash
# Source checkout (from ansible/):
ansible-playbook -i /path/to/inventory playbooks/health_check.yml
# Installed collection:
ansible-playbook -i /path/to/inventory network.evpn_gateway.health_check
# Check only one side:
ansible-playbook -i /path/to/inventory network.evpn_gateway.health_check --limit cloud_infra
```

The playbook targets only `cloud_infra` and `onprem`. Checks use
peers' `evpn_bgp_ip` values from `cloud_workload`, or discover frr-k8s pods
using the controller's kubeconfig when that group is empty, including in
appliance-only runs. Workload hosts are not contacted over SSH.

Deploy always runs these checks fabric-only (`evpn_health_check_workload: false`);
the standalone playbook honors an inventory-set `evpn_health_check_workload`
(default false): set it true to also assert the workload BGP sessions, EVPN
prefixes and per-VNI remote VTEPs.

Each role's `health_check` entry point shares its complete `main` argument
spec. Reuse the deployment inventory and variables, including inputs the
health checks do not themselves consume; there is no reduced health-only
input contract.

See the [relay](roles/evpn_cloud_infra/README.md#health-checks) and
[appliance](roles/evpn_onprem_appliance/README.md#health-checks) requirements.
Production checks cover FRR, BGP/EVPN and conditional WireGuard or IPsec state.
For WireGuard and IPsec, appliances also record loss and average RTT over 20 pings
to each workload VTEP; total loss to any peer, or no peers, fails. These probes
do not test workload reachability or VLAN isolation. Those checks belong to
the test collection. Direct callers of the removed `evpn_health_check` role
must switch to this playbook or the owning role's `tasks_from: health_check`.
The IPsec telemetry switch is `evpn_aws_vpn_health_check`.
The transport preflight moves to the `evpn_preflight` role's `main` entry point.
Rename its settings from `evpn_health_check_accept_internet_mode_limits` and
`evpn_health_check_workload_mtu` to `evpn_preflight_accept_internet_mode_limits` and
`evpn_preflight_workload_mtu`, respectively. The `evpn_health_check_baseline`
statistics key keeps its existing name.

## Required variables

See each role's `meta/argument_specs.yml` for its full schema. The shared
ones (`evpn_transport_type`, `evpn_bgp_workload_asn`, `evpn_stretches`) are normally set once in
`inventory/group_vars/all.yml`. Set `evpn_bgp_ip`, `evpn_bgp_asn`, trunk and monitoring settings per host;
keep `evpn_aws_vpn_bgp_asn` under `onprem`. Notably:

- **`evpn_aws_admin_cidr`** has no safe default — `evpn_aws_infra`
  fails closed until you set it, unless you explicitly set
  **`evpn_aws_allow_open_admin_cidr: true`** to allow `0.0.0.0/0`
  (disposable labs only). See that role's README.
- **`evpn_aws_region`** — cross-check it matches the region you intend to
  provision in.
- **`evpn_preflight_workload_mtu`** (WireGuard and IPsec): your CUDN/VLAN IP MTU. Unset (0), the
  preflight reads it from the cluster on the control node, as peer discovery does, and fails if it cannot.
- **`evpn_preflight_accept_internet_mode_limits`** must be `true` for WireGuard or
  IPsec. Set both in `group_vars/all.yml`, which provisioning reads on the control node. See the
  [preflight README](roles/evpn_preflight/README.md).

## Input validation

`playbooks/deploy.yml` checks the appliance and relay inputs before changing any host; a failure
stops deployment. `--limit` also limits which hosts are checked. Each role can be used independently
and checks its inputs before making changes; a complete fabric inventory is not required.

To check appliance and relay inventory for deployment, run `ansible-playbook playbooks/validate_inventory.yml`.
See the [appliance](roles/evpn_onprem_appliance/README.md) and
[relay](roles/evpn_cloud_infra/README.md) READMEs for input requirements and transport limitations.

To check input correctness and readiness without deploying, run
`ansible-playbook playbooks/preflight.yml`. It imports `validate_inventory.yml` first,
then runs shared transport checks followed by the appliance role's preflight.
`deploy.yml` imports this playbook before configuring either side, without a separate
upfront validation pass. The appliance preflight entry point shares `main`'s complete
argument specification but does not run semantic input validation itself. It runs
uplink detection only for multihoming, targets only selected appliances, and can
contact them for non-IPsec route queries.
Appliance deployment still calls `validate`, then `preflight`, before configuration
to protect direct role users. AWS provisioning continues to call only the shared
`evpn_preflight` role on localhost.

## Known limitations (tracked, not all fixed here)

This collection was restructured from the prototype with the fixes
`source-audit.md` identified as in-scope for the Ansible content
specifically:

- Removed `host_key_checking = False` from `ansible.cfg`.
- Fixed a `playbook_dir`-relative cross-role include that broke once
  installed from a real collection (`evpn_onprem_appliance`).
- Gather service facts before deployment so monitoring can select the correct
  runtime. FRR uses the appliance's `frr-container.service` and embedded image.
- `evpn_aws_infra` no longer opens SSH/WireGuard to `0.0.0.0/0`
  unconditionally; it requires an explicit admin CIDR.
- Added a defensive EVPN `maximum-prefix` to the FRR templates.
- Replaced hardcoded `hostvars['infra-router']`/`hostvars['workload-router']`
  lookups (and static `hostname` lines) with the `cloud_infra` and `cloud_workload`
  inventory groups and `inventory_hostname`, so renaming those inventory hosts
  does not require template edits.
- Use the embedded payload's FRR version instead of deriving a version from an
  inventory image tag.
- Replaced hardcoded WireGuard `AllowedIPs` CIDRs with values derived from
  `evpn_stretches` (server side) and the
  `evpn_aws_infra_vpc_cidr`/`evpn_aws_workload_vpc_cidr` variables
  (client side) — both default to their previous hardcoded values if
  left unset.
- Replaced `/24`-assumption bridge-SVI and namespace-IP derivations
  (`ansible.utils.ipaddr`/`ipmath` now read the actual prefix length from each
  stretch's `subnet`) and the regex-derived on-prem tunnel `/24` (now the
  host's explicit `evpn_wireguard_tunnel_ip` prefix) — so non-`/24` stretches and tunnel subnets are no longer
  silently mishandled.
- Added `ansible.utils` (used via `ipsubnet` but undeclared) to
  `galaxy.yml` dependencies.
- Added `galaxy.yml`, `meta/runtime.yml`, per-role `meta/argument_specs.yml`
  and `README.md`, control-node dependency files (`requirements.txt`,
  `bindep.txt`, `meta/execution-environment.yml`), `.ansible-lint`/`.yamllint`,
  and a tarball content-allowlist check — all required or recommended by
  `ci-bootstrap-spec.md` and previously missing entirely.
- Excluded the real `inventory/hosts.yml` (held real lab public IPs) from
  this import; only the safe `hosts.yml.j2` template is included.

Still open, and **not** resolved by this change (see linked docs for
ownership):

- No real BGP inbound/outbound policy (route-maps/prefix-lists/route-target
  filtering) — only a defensive `maximum-prefix` backstop; IPsec underlay IPv4 uses prefix lists. Needs
  Networking to design the actual policy
  (source-audit.md §1, "No BGP policy or limits").
- `evpn_aws_infra`, including `teardown_aws.yml` for every transport, needs the AWS CLI, which
  AAP's supported EE lacks.
- The image's exporters bind loopback and are unauthenticated; scraping them from another
  host is not supported yet.
- Hosts without the appliance image, such as `provision_aws.yml`'s CentOS cloud routers,
  run no exporters.
- Collection shape (layout) and publication channel are unresolved.
- The router AMI is selected by a "latest CentOS Stream 10" lookup, not a
  pinned release identity; upstream builds are rolling and get deregistered,
  and the image type is not guaranteed. A release-identified base belongs to
  the runtime payload work (source-audit.md §2).
- The CI install smoke resolves collection dependencies from the CI image in offline
  mode or from Galaxy in online mode and discovers installed roles. Builder introspection
  lists Python/system dependencies;
  it does not install or exercise them.
- The appliance does not enforce inter-tenant (VNI/VLAN) data-plane isolation:
  with a VLAN-per-subnet layout, `ip_forward` plus a per-VNI SVI gateway in the
  global routing table means it routes between tenant subnets. The health-check
  "VLAN isolation" assertion is disabled pending a decision on the intended
  model (VRF-per-tenant or a forwarding filter, or accepting inter-tenant
  routing). CORENET-7508 calls for L2/VNI isolation testing in integration CI.

## Feedback and contributing

Report bugs in [OCPBUGS](https://redhat.atlassian.net/browse/OCPBUGS) under the
`Networking / evpn-gateway-appliance` component, request features in
[issues](https://github.com/openshift/evpn-gateway-appliance/issues), and report
vulnerabilities privately to
[Red Hat Product Security](https://access.redhat.com/security/team/contact).
Contribute by pull request to the
[source repository](https://github.com/openshift/evpn-gateway-appliance): sign
off each commit (`git commit -s`), start the title with a Jira key
(`CORENET-1234: ...`) or `NO-JIRA:`, and pass `make check OFFLINE=1` from its
root. Changes that add major functionality must add tests to the Molecule
(`ansible/extensions/molecule`) or e2e (`test/e2e`) suites.

## License and conduct

Apache-2.0; see [LICENSE](LICENSE). Contributors follow the
[Ansible Code of Conduct](https://docs.ansible.com/ansible/latest/community/code_of_conduct.html).
