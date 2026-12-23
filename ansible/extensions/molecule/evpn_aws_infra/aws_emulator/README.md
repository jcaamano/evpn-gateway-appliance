# evpn_aws_infra/aws_emulator

Controller-only AWS lifecycle tests against a local [AWS Emulator](https://docs.aws.amazon.com/emulator/latest/userguide/what-is-service.html).
No appliance container, no cloud credentials, no Podman socket: the emulator vends
its own per-run keys, and provisioning never contacts the synthetic appliances.
Run it through the lane entry point, which owns the emulator container:

```bash
test/e2e/run_aws_emulator.sh
```

The runner builds the `aws-emulator` image (always the latest package; never a
pinned version), starts it on loopback port 9593 with telemetry off, runs this
scenario, and always finalizes: both projects are torn down through the real
teardown playbook, re-checked for emptiness, and the container is stopped — also
when a case fails, with the scenario's and the finalizer's results reported
separately. Prerequisites: docker, network access to build the image, the AWS
CLI v2, molecule, and a Python with boto3 for the `amazon.aws` modules.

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

Running the scenario through the molecule `--all` lane (the live-host CI lane)
without a runner-provided emulator is a documented no-op; the runner sets
`EGA_AWS_EMULATOR_REQUIRED=1`, which turns a missing emulator into a failure.
