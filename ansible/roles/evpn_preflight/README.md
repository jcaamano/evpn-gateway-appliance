# evpn_preflight

Shared, read-only checks that block provisioning or deployment when transport
settings are unsuitable. The role's `main` entry point currently checks
internet-mode acknowledgment and workload MTU. See
[`meta/argument_specs.yml`](meta/argument_specs.yml) for its input contract.

## When it runs

- `playbooks/preflight.yml` calls this role for every selected host in
  `onprem:cloud_infra`, using each host's inventory settings, after importing
  `validate_inventory.yml`. `deploy.yml` imports the preflight playbook before changing any host.
- `provision_aws.yml` calls it on localhost before creating AWS resources.
- The preflight playbook can also be run independently.

This role's checks do not contact the selected appliance or relay: assertions run on the
controller, and cluster queries are delegated to localhost without privilege
escalation. No appliance addresses or interfaces are required. This role is
separate from the appliance role's `preflight` entry point, which the same playbook
calls afterward for selected appliances and which can query their uplink routes.

## Inputs and checks

- `evpn_transport_type` selects `wireguard`, `aws_vpn` or `direct-connect`.
- WireGuard and IPsec require `evpn_preflight_accept_internet_mode_limits: true`;
  the failure lists their limits. Its default is false.
- The workload IP MTU must fit the transport's budget: 1370 bytes for WireGuard,
  1388 for IPsec. `evpn_preflight_workload_mtu` declares the workload
  (CUDN and on-premises VLAN) IP MTU. With its default of 0, the controller reads
  the largest of the stretches' CUDN `mtu` values, matching `evpn_stretches[].vlan` to
  VNI `10000 + vlan` and falling back to the cluster's `clusterNetworkMTU`.
  Discovery failure blocks the run.

Set both `evpn_preflight_*` variables in `group_vars/all.yml` so provisioning sees
them on the controller. This role does not require the complete appliance or
relay deployment inputs. On-premises interface MTUs are not inspected, and the
checks do not configure MTU or MSS clamping. Direct Connect is not checked yet;
its common post-deploy health checks remain.
