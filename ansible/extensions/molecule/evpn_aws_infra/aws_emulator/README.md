# evpn_aws_infra/aws_emulator

Controller-only AWS lifecycle tests against a local [AWS Emulator](https://docs.aws.amazon.com/emulator/latest/userguide/what-is-service.html).
No appliance container, no cloud credentials: the emulator vends
its own per-run keys, and provisioning never contacts the synthetic appliances.

Runs through the molecule lane (`test/e2e/run_molecule.sh`), like every other
scenario; `EGA_SCENARIOS=evpn_aws_infra/aws_emulator` narrows a run to it. The
lane prepares the emulator image — run_remote.sh builds it on the lane host
with `make aws-emulator-image` when no prebuilt reference is supplied, or a
supplied `EGA_AWS_EMULATOR_IMAGE` reference is used as-is:

```bash
# run_remote.sh builds the emulator image on the lane host (needs network):
EGA_SCENARIOS=evpn_aws_infra/aws_emulator FRR_IMAGE=<frr> NODE_EXPORTER_IMAGE=<ne> \
test/e2e/run_molecule.sh

# Disconnected / prebuilt: the reference must already be in the target Podman
# store (build it there first with `make aws-emulator-image`); there is no
# build fallback:
EGA_SCENARIOS=evpn_aws_infra/aws_emulator EGA_AWS_EMULATOR_IMAGE=localhost/aws-emulator:latest \
FRR_IMAGE=<frr> NODE_EXPORTER_IMAGE=<ne> test/e2e/run_molecule.sh
```

A run without a usable image reference fails in the create phase — there is no
build fallback in the container.

The scenario's sole Molecule platform is the emulator container: `create`
starts it as a sibling container on the lane host's runtime (latest stock
package, telemetry off, loopback-only publish on a per-run port) and records
the per-run port in the lane work mount; the emulator's per-run CA, config and
credentials land there too, so every phase reads them from a stable path.
`prepare` proves the emulator identity through the CLI and the SDK before
seeding the EC2 key pair and the FIS failure-injection role and template.
`cleanup` tears both projects down through the real teardown playbook and
asserts emptiness while the emulator is still reachable — on the success path
and after a failed case (molecule runs cleanup+destroy on failure; the
entrypoint adds one idempotent destroy pass when a failing cleanup phase would
otherwise leak the container). `destroy` removes only the scenario-owned
container and scratch state.

## Cases

1. **WireGuard**: provision → read back VPCs, route tables (default via IGW,
   cross-VPC via TGW, on-prem /32 via TGW and via the infra router's ENI), the
   TGW default-association route table's static and propagated routes, the two
   routers (running, source/dest check off, test key) and both security groups'
   ingress → parse the generated `inventory/hosts.yml` and match it against the
   API state (secret-free) → teardown, then a second teardown on empty state →
   assert nothing project-tagged survives.
2. **AWS VPN**: provision the two-appliance pair → require both VPNs' names,
   tunnel inside CIDRs, outside IPs, PSKs, pinned non-secret options and
   telemetry shape → require the on-prem /32 routes to target the TGW (no ENI
   route) → reprovision is refused before any mutation → the `vpn_handoff`
   entry point produces a matching, secret-free handoff → the `vpn_status`
   entry point fails on the emulator's DOWN telemetry (bounded via
   `evpn_aws_vpn_status_retries`/`delay`) → teardown → emptiness.
3. **Injected failure**: AWS Emulator FIS fails `CreateVpnConnection` for an
   assumed-role credential while provisioning runs under it, cutting the run
   mid-way; the case requires the partial state (VPCs, TGW, routers, a customer
   gateway) to exist and the generated inventory to be untouched, then tears it
   down with a minimal inventory that selects a non-VPN transport.

The appliance SSH readiness waits (tag `ssh_wait`) are the only skipped tasks;
every AWS call and validation runs.

## Emulator gaps measured here (not worked around with fixtures)

Recorded with the evidence table in the
[plan spec](https://github.com/openshift/evpn-gateway-appliance/blob/main/plans/context/evpn-aws/aws-emulator-provisioning-spec.md):

- `ec2_vpc_net`'s `DescribeVpcs` `cidr-block` filter is rejected, so VPC
  creation/attributes stay on the AWS CLI (`tasks/main.yml` explains why).
- `DescribeTransitGatewayVpcAttachments` rejects `tag:*` filters, so teardown
  scopes attachments by the project's TGW IDs — which is also the correct AWS
  behavior, since AWS refuses to delete a TGW with attachments.
- Deleted VPN connections never release their `TunnelInsideCidr` allocations, so
  the injected-failure case uses fresh inside CIDRs.
- `VgwTelemetry` is always DOWN (no real tunnel negotiates), so the status-UP
  path is not representable on stock; the scenario covers the failure path.
- Molecule phase processes may inherit a credential context (for example an
  exported `AWS_PROFILE`) from the controller: every phase pins
  `AWS_PROFILE` to the emulator config's default profile.
