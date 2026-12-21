# network.evpn_gateway_test

Test-only companion collection for the EVPN Gateway Appliance e2e lane
([`test/e2e/`](../e2e/README.md)). **Not published** — it is built and installed into
the e2e execution environment next to `network.evpn_gateway` so the lane can stand
up a simulated on-prem side and AWS VPN endpoint and verify the fabric.

It exists so the production collection's contract stays clean: the appliance role
takes a real `evpn_trunk_interface`, and everything that only makes sense in the
emulated fabric (fabricating a trunk and fake on-prem hosts, pinging from them)
lives here instead.

## Simulation workload

Production `deploy.yml` discovers OCP frr-k8s pods into `cloud_workload`
when the group is empty. This collection carries the simulation path: the
emulated scenario lists a standalone VTEP in `cloud_workload`, runs
`network.evpn_gateway_test.deploy_workload`, then `network.evpn_gateway.deploy`
(the non-empty group keeps discovery out of the way).

For an AWS lab, leave `cloud_workload` empty and run the same `deploy_workload`
playbook with `-e evpn_test_aws_workload=true` using inventory that defines:

- `evpn_test_aws_private_subnet` and `evpn_test_aws_public_subnet`: the IDs printed
  by `network.evpn_gateway.provision_aws`.
- `evpn_test_aws_workload_ami` and `evpn_test_aws_workload_ssh_user`: a Linux AMI
  with cloud-init, NetworkManager, and SSH, and its login user.
- `evpn_test_aws_workload_inventory`: an absolute path to a new YAML file in an
  existing directory.
- `evpn_aws_project_name`, `evpn_aws_ssh_key_name`, and `evpn_aws_admin_cidrs`:
  the lab project, EC2 key pair, and allowed SSH source CIDRs. Use the same
  `evpn_aws_region` and VPC CIDRs as provisioning.

The playbook configures the new instance and writes its public SSH address and
private VTEP address to the lab inventory. Pass that file as an additional `-i`
source to `network.evpn_gateway.deploy`. To reconfigure the host, rerun
`deploy_workload` with that file and omit the AWS opt-in. Use
`network.evpn_gateway_test.teardown_aws_workload` with the same project and region
before `network.evpn_gateway.teardown_aws`, then remove the generated lab inventory.

## Roles

| Role | Purpose |
| --- | --- |
| `evpn_onprem_appliance_sim` | Simulate the on-prem customer side the appliance attaches to: a VLAN trunk bridge, per-stretch VLAN sub-interfaces, and a network namespace per stretch acting as an on-prem host. `tasks/health_check.yml` asserts those hosts can reach the cloud gateway and, for IPsec, that the appliance drops the non-VPC test prefix and advertises only `evpn_bgp_ip/32` (AC3); `tasks/teardown_check.yml` checks what the appliance's teardown leaves. |
| `evpn_cloud_workload` | Standalone workload VTEP for the emulated scenario. |
| `evpn_aws_vpn_sim` | IPsec scenario only: two Libreswan responder connections per appliance VPN on the TGW plus FRR ASN 64512 advertising the VPC CIDRs plus the non-VPC test prefix 192.0.2.0/24 and installing the learned on-prem route. Uses the node image's FRR service. |
| `evpn_kind_workload` | Kind-scenario workload fixtures: `tasks/cudn.yml` applies the primary CUDN and route advertisements as post-deploy test fixtures; `tasks/create_pod.yml` applies the agnhost pod on the primary CUDN and extracts its stretched address and MAC; `tasks/delete_pod.yml` removes it and waits for the deletion. |
| `evpn_tests` | Kind-scenario assertions: `tasks/evpn_onprem_l2_reachability.yml` checks the appliance learned the pod's type-2 route and reaches its stretched address. |

## Playbooks

| Playbook | When | What |
| --- | --- | --- |
| `network.evpn_gateway_test.simulate` | before `network.evpn_gateway.deploy` | build the simulated on-prem environment; for IPsec, add the TGW in memory and configure the AWS VPN endpoint there |
| `network.evpn_gateway_test.deploy_workload` | before `network.evpn_gateway.deploy` | deploy the standalone workload VTEP |
| `network.evpn_gateway_test.health_check` | after the deploy | simulated-host data-plane checks; with a standalone VTEP in cloud_workload, also its workload-side checks |
| `network.evpn_gateway_test.monitoring` | after `health_check` | check that turning frr-metrics off masks it, that it recovers after an FRR crash with FRR's SELinux label, loopback binding, an Established BGP session, received prefixes and that every served `frrk8s_` family is in `monitoring/frrk8s-metrics.txt` |
| `network.evpn_gateway_test.evpn_cudn_fixture` | after the deploy (kind scenario) | apply the primary CUDN and route advertisements as test fixtures (the inputs for the checks the kind scenario's deploy leaves to the role defaults) |
| `network.evpn_gateway.health_check` | after the fixtures (kind scenario); after the deploy (emulated, multihoming and ipsec scenarios) | standalone validation; the scenario inventories set `evpn_health_check_workload: true`, so it also asserts the workload BGP sessions, EVPN prefixes and per-VNI remote VTEPs |
| `network.evpn_gateway_test.evpn_l2_reachability` | after the strict health check (kind scenario) | apply a pod on the primary CUDN and assert the appliance learned its type-2 route and reaches its stretched address (ICMP + HTTP) |
| `network.evpn_gateway_test.teardown` | on cleanup (non-clab runs) | remove the simulated on-prem environment and the standalone VTEP |
| `network.evpn_gateway_test.multihoming` | after `network.evpn_gateway.deploy` | verify LACP, BFD, EVPN routes and failover across appliance, access-link, and relay outages with a kind workload |
