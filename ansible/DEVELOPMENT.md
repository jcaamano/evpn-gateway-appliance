# Ansible collection development notes

## Collection build and CI

| Path | Purpose |
| --- | --- |
| `galaxy.yml`, `meta/runtime.yml` | Collection identity and metadata |
| `requirements.txt`, `bindep.txt` | Controller Python and system dependencies |
| `meta/execution-environment.yml` | Execution environment dependency pointers |
| `tools/check-collection-tarball.sh` | CI: assert the built tarball ships only approved paths |

CI tests ansible-core 2.21 on Python 3.12 (`Dockerfile.ci`). A supported
ansible-core/Python/AAP matrix remains to be defined.

The CI install smoke resolves collection dependencies from the CI image in
offline mode or from Galaxy in online mode and discovers installed roles.
Builder introspection lists Python and system dependencies; it does not
install or exercise them.

## Validation and health checks

`playbooks/preflight.yml` imports `validate_inventory.yml` first, then runs
shared transport checks followed by the appliance role's preflight.
`deploy.yml` imports this playbook before configuring either side, without a
separate upfront validation pass. AWS provisioning calls only the shared
`evpn_preflight` role on localhost.

Deployment ends by running `health_check.yml`, which calls the cloud and
on-premises roles' `health_check` task entry points. Deploy runs these checks
with `evpn_health_check_workload: false`; the standalone playbook honors an
inventory-set `evpn_health_check_workload` (default false).

Each role's `health_check` entry point shares its complete `main` argument
spec. Reuse the deployment inventory and variables, including inputs the
health checks do not themselves consume; there is no reduced health-only
input contract. The VTEP probes do not test workload reachability or VLAN
isolation. Those checks belong to the test collection.

## Teardown

Teardown returns FRR to a minimal configuration while leaving its service
enabled and running. It stops and disables any deployment WireGuard tunnel,
removes any appliance-owned AWS IPsec (Libreswan) connections and their
configuration, and removes appliance-owned networking. Monitoring is unchanged.
Teardown is safe to repeat or run after a partial deployment. It does not
change the OpenShift workload peers. Standalone dev/test VTEPs are managed
separately by the test collection's teardown playbook.

AWS resources, installed packages, embedded images, and host-wide IP-forwarding
settings are retained. `teardown_aws.yml` destroys the AWS resources.

## Known limitations

- No real BGP inbound/outbound policy (route-maps, prefix lists, and route-target
  filtering) beyond a defensive `maximum-prefix` backstop. IPsec underlay IPv4
  uses prefix lists. See the [source audit](../plans/context/evpn-aws/source-audit.md#1-security--identity-findings).
- The appliance does not enforce inter-tenant (VNI/VLAN) data-plane isolation:
  with a VLAN-per-subnet layout, `ip_forward` plus a per-VNI SVI gateway in the
  global routing table means it routes between tenant subnets. The health-check
  VLAN isolation assertion is disabled pending a decision on the intended
  model (VRF-per-tenant or a forwarding filter, or accepting inter-tenant
  routing). CORENET-7508 calls for L2/VNI isolation testing in integration CI.

## Appliance role notes

- [Cloud appliance](roles/evpn_cloud_infra/DEVELOPMENT.md)
- [On-premises appliance](roles/evpn_onprem_appliance/DEVELOPMENT.md)
