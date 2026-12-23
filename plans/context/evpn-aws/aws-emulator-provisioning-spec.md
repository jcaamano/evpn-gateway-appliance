# AWS provisioning modules and emulator lifecycle tests

**Status:** The module migration and the controller-only lifecycle lane are implemented on this
branch, and the lane runs through the shared Molecule harness
([section 3](#3-build-the-molecule-scenario-and-add-only-measured-fixtures)), measured against
AWS Emulator `1.0.1367` (commit
`dc9cc800f0b8f8c8904f3e325157074d5517a3c8`, release date 2026-12-23): see
[measured evidence](#measured-evidence) and the [lifecycle lane](#aws-emulator-lifecycle-lane).
The retained-CLI decisions and coverage limits below are the recorded outcomes. This addresses
the [AWS role and certified content finding](source-audit.md#aws-role-and-certified-content)
and follows the [Molecule test placement contract](ci-bootstrap-spec.md#test-placement).

## Branch and behavior baseline

Work on `work/aws-emulator-provisioning` from upstream `main` at `c9185f88`. Keep this work independent of
[PR #98](https://github.com/openshift/evpn-gateway-appliance/pull/98). Inspect the base again before editing:

| Area | `main` at `c9185f88` | If PR #98 at `2c1a4302` has landed before implementation |
| --- | --- | --- |
| Public entry points | [`provision-aws.yml`](../../../ansible/playbooks/provision-aws.yml), [`teardown-aws.yml`](../../../ansible/playbooks/teardown-aws.yml) | Use `provision_aws.yml` and `teardown_aws.yml`, including the collection-qualified entry points. |
| Lab topology | Two VPCs, one public subnet and IGW each, one TGW with two VPC attachments, one EC2 router per VPC, all in one AZ. | Assert the cloud appliance in the infra VPC and the public/private workload subnet, NAT, EIP and route-table lifecycle from the new base. There is no second router in the core playbook; the optional lab workload is outside this scenario. Recheck every route and teardown dependency against merged code. |
| Inventory | Provision renders `inventory/hosts.yml` from `inventory/hosts.yml.j2` relative to the playbook. Test in an isolated collection copy. | `tasks/inventory.yml` writes `aws.generated.yml` beside the first inventory source (or inside it if a directory). Assert that the supplied inventory stays intact and the overlay composes with the shipped example. |
| Inputs and cleanup | Single admin CIDR; teardown already uses `amazon.aws` for most resources. | Preserve the plural admin-CIDR contract and its compatibility behavior, expanded instance-state lookup and workload cleanup. |

Run the normal provisioning and independent teardown playbooks as separate processes on the controller. Preserve
preflight-before-mutation, explicit region, credential provider behavior, resource names, `Project` tags, topology,
routes, and output facts and inventory consumed by callers. Provisioning remains non-idempotent: clean up before retrying.
Preserve the AWS VPN preflight's refusal to create a second set of project VPNs. Teardown must take only the relevant
inventory context (region, project) and discover resources from AWS; it must check for VPNs for every transport, even
when provisioning failed before emitting inventory. Do not add a blanket project-exists guard as part of this migration.

## 1. Establish probe evidence before migrating

Use the current [AWS Emulator release](https://github.com/aws/aws-emulator/releases/latest) as the free, token-free candidate.
Use stock AWS Emulator first. LocalStack is excluded. The earlier published-evidence check of v1.0.1367
(scored revision `dc9cc800f0b8f8c8904f3e325157074d5517a3c8`, corpus `f50b34c641b6bf6672ece25e44e6ac269475d276`)
returned `WILL NOT WORK` under a rubric that counts unverified behavior as failure. The filtered TGW route-table trace
also exercised tags and deletion; the report did not isolate its failing assertion. Basic TGW VPN lifecycle passed;
the related PSK round-trip mismatch was for a virtual private gateway. Neither establishes how the appliance's exact
TGW calls behave. Record the actual results on the installed release; the earlier version is evidence, not an install pin.

1. **Controller and endpoint smoke.** Use the [AWS Emulator user guide](https://docs.aws.amazon.com/emulator/latest/userguide/)
   for installation. Record `aws-emulator -v`, AWS CLI, `ansible-core`, `amazon.aws`, Python interpreter, boto3 and
   botocore versions. Start an owned, fresh emulator on a distinct loopback port, one region (`us-west-2`), telemetry off.
   Run on a controller that can reach that loopback address. Check `/__admin/health` over HTTPS with this run's CA.
   In a child process set `AWS_ENDPOINT_URL`, `AWS_CONFIG_FILE`, `AWS_SHARED_CREDENTIALS_FILE`, `AWS_CA_BUNDLE`,
   `AWS_REGION`, `AWS_DEFAULT_REGION`, `AWS_EC2_METADATA_DISABLED=true` and `AWS_PAGER` using the run's endpoint, config,
   credential file and CA. Start from a sanitized environment: clear inherited credentials, profiles, role/web-identity
   and container credential inputs, service-specific endpoint overrides, and proxy settings that could route loopback
   elsewhere. Require STS account `000000000000` (public-safe: ok — emulator identity) from both the CLI and boto3, with boto3 using the interpreter selected
   for localhost by Ansible; fail before any mutation if either endpoint or identity differs. Confirm a real
   `amazon.aws` read uses the same endpoint and CA. Prefer environment configuration; the role currently exposes no
   endpoint override. No live AWS credentials, TLS bypass or auth token for acquiring/running the emulator.
2. **Seed minimal test inputs.** Use a disposable copy of the collection or its installed build, synthetic inventory and
   a test-local EC2 image/key pair. Discover or seed those through supported emulator APIs; pass the resulting AMI ID
   through `evpn_aws_ami` for the full lifecycle. Probe the default CentOS lookup independently (public owner, name and
   x86_64 filters, latest `CreationDate`) using seeded data if the emulator can model it. An explicit AMI in lifecycle
   tests is not evidence that the default lookup works. Use a restricted synthetic admin CIDR, and distinct on-premises
   BGP addresses and customer gateway IPs. Build valid one-appliance and two-appliance inventories from the argument
   specs and existing tests; use four distinct permitted tunnel inside `/30`s for the pair. Use no private lab data.
3. **TGW lookup and route through the exact attachment.** Create a tagged TGW with the role's default association and
   propagation settings, plus both VPC attachments in `available`. Run the old lookup with
   `describe-transit-gateway-route-tables --filters Name=transit-gateway-id,Values=<tgw-id>` and check the selected table's
   ID and parent TGW. Separately run `describe-transit-gateways --transit-gateway-ids <tgw-id>` and read
   `TransitGateways[0].Options.AssociationDefaultRouteTableId`. The installed `ec2_transit_gateway_info` exposes the
   AWS field as `transit_gateways[0].options.association_default_route_table_id`; that is a module shape observation,
   not confirmation the emulator populates the field. Require exactly one matching TGW with a nonempty table ID.
   For each viable lookup, exercise `CreateTransitGatewayRoute` with the returned table ID, an on-premises VTEP `/32`
   and the **infra VPC attachment ID**. Search the table via `SearchTransitGatewayRoutes` with an exact-match destination
   filter and check route type, state and attachment ID. Use separate prefixes or clean up between probes. If the old
   lookup works, check that it identifies the same default association table; if it fails, record that separately.
   Also read VPC routes to prove the TGW/IGW/ENI targets: API acceptance without readback is incomplete evidence.
4. **TGW-backed VPN round trip.** Use the request in `vpn_connection.yml` and the complete pinned profile in `vpn.yml`
   for both tunnels, with `StaticRoutesOnly: false`, project/name tags and AWS-generated keys. Verify CGW IP, normal and
   extended ASN inputs/readback, TGW ID and Amazon-side ASN, readiness, the exact two requested inside CIDRs and valid
   outside IPv4 addresses. Verify every pinned non-secret field on both tunnels, including AWS's `IkeVersions` and
   `DpdTimeout*` readback spelling. Inspect key presence without ever printing values or the full VPN response/XML.
   Compare describe-by-ID with the real `ec2_vpc_vpn_info` result. Verify conjunction of `tag:Project`, wildcard
   `tag:Name` and `state: available` using same-project wrong-name, other-project and wrong-state controls where
   representable. Verify the tag-only teardown lookup includes a pending VPN. Delete through `ec2_vpc_vpn`, read back
   the VPN TGW attachment using `resource-type=vpn` and exact VPN resource IDs, then delete CGWs and the TGW in order.
   Distinguish AWS-shaped deleted/tombstone records from leaks. Record telemetry shape; do not expect live `UP` tunnels.
5. **Run both stock lifecycle paths.** With only the appliance SSH wait bypassed, run WireGuard and AWS VPN through the
   real provision playbook on separate clean state, verify routes and inventory, then run the real teardown playbook
   even if provisioning fails. Probe the same path after each module group changes: modules can add describe calls,
   resource matching, tagging calls and waiters that a CLI probe never exercised. Record the first failed task and
   exact API call/filter/field or waiter condition, and whether upstream evidence covers it. Do not conflate missing
   capabilities, client incompatibilities and fixture input errors. Keep a short checked-in evidence table in excluded
   development notes or this spec: release/revision, method, expected behavior, observed behavior, stock/fixture coverage
   and any retained CLI rationale. Keep raw logs and credentials outside the tree.

## 2. Migrate provisioning in dependency order

Start with [`tasks/main.yml`](../../../ansible/roles/evpn_aws_infra/tasks/main.yml) and follow consumers in `vpn*.yml`,
the inventory writer and [`teardown.yml`](../../../ansible/roles/evpn_aws_infra/tasks/teardown.yml). Use FQCNs and
verify arguments, return schemas and implicit API calls against `ansible-doc` and installed source. The baseline
collection advertises `amazon.aws >=9.0.0`; the CI image installs 11.5.0. The module surface below was inspected on
11.4.0. Check the minimum and CI versions with the supported controller Python/SDK (including the Python 3.14 concern
in `main.yml`); if migration needs a higher minimum, justify it and update the declared contract and CI together.
Retain the existing CLI dependency while calls remain; do not add `community.aws`.

| Order | Current operations | Replacement and parity checks |
| --- | --- | --- |
| 1 | `DescribeImages` / select AMI | `amazon.aws.ec2_ami_info` with the same owner, name and architecture; sort by `creation_date` descending (or ascending and take last) and require a result. A supplied AMI bypasses lookup. |
| 2 | `CreateVpc` and enable DNS hostnames; `CreateSubnet` and enable public IPv4 mapping; create/attach IGW | `ec2_vpc_net` (`multi_ok: true` preserves fresh VPC creation), `ec2_vpc_subnet` (`map_public: true` for public subnets), `ec2_vpc_igw`. Verify DNS support/hostnames, exact CIDRs and `<region>a` placement, subnet public IPv4 setting, IGW attachment and tags. Inspect module reuse/matching and tag timing so a different project's object is not adopted and partial creations remain discoverable. Include pre-existing unrelated resources in tests. |
| 3 | Find main VPC route tables; add IGW default, cross-VPC TGW and on-premises routes (including the VPN include's infra-to-TGW route) | `ec2_vpc_route_table_info` using `vpc-id` and `association.main=true` and exactly one result; update that table by ID with `ec2_vpc_route_table` (`lookup: id`, no implicit reassociation or purge). Explicitly preserve unrelated routes, associations and tags. Verify `gateway_id`, `transit_gateway_id` and `network_interface_id` routes. The module can use `ReplaceRoute` on conflicting destinations, whereas the CLI tolerates duplicates; verify parity before converting (use a read/diff or retain that narrow CLI path if needed). Keep route updates after their targets are available. |
| 4 | Create/wait for TGW, then create/wait for both VPC attachments | `ec2_transit_gateway` and `ec2_transit_gateway_vpc_attachment`, with exact IDs, tags, subnet, and availability waits. Preserve association/propagation, DNS, VPN ECMP and Amazon ASN defaults. Verify the modules' resource matching, wait conditions and returned attachment IDs on the supported versions. |
| 5 | Create SGs and authorize ingress | `ec2_security_group`: preserve names, descriptions, tags and default egress. Include SSH from the configured admin CIDR(s), WireGuard UDP on infra only for WireGuard, and all protocols from the VPC CIDRs and expected on-premises VTEP `/32`s on the applicable groups. Verify the entire ruleset, including absence of WireGuard ingress for VPN and no implicit `0.0.0.0/0` admin ingress. Surface unexpected write failures rather than reintroducing shell error suppression. |
| 6 | Launch/wait for EC2; disable source/dest check; read private/public IP and infra primary ENI | `ec2_instance` (`count: 1` per launch) and `ec2_instance_info` as needed. Preserve AMI, type, key, subnet, SG and tags; do not use `exact_count` against a broad filter or silently reuse other instances. Verify the effective instance/ENI source/dest setting, running state and address readback by ID. Select the primary ENI by device index; pass its ID into the non-VPN infra route. Keep the public fact names expected by the inventory writer. Keep real AWS SSH readiness in the default path. |
| 7 | Non-VPN TGW route table lookup and static route writes | Use `ec2_transit_gateway_info` by TGW ID for the default association table only after the [TGW route probe](#1-establish-probe-evidence-before-migrating) proves the ID works. Validate the table ID before writing. If unavailable, keep the current lookup and record the evidence gap; do not synthesize a table ID in production. Keep CLI `CreateTransitGatewayRoute` unless an equivalent is verified. |
| 8 | VPN customer gateway and connection lifecycle | Keep CLI CGW create/describe/delete (including extended ASN), CLI VPN creation with both full tunnel option sets, and CLI VPN-attachment deletion wait unless verified equivalents exist. The installed `ec2_vpc_vpn.tunnel_options` accepts only `PreSharedKey`, `TunnelInsideCidr` and `TunnelInsideIpv6Cidr`; it cannot send the full pinned profile. Provisioning readback can move to `ec2_vpc_vpn_info` only after proving ID selection, readiness and full non-secret validation with normalized field names and `no_log`. Keep the existing module preflight, handoff/status reads and deletion. Keep AWS-generated keys out of inventory and logs. |

The order lists reviewable migration groups; it does not move SG or route writes ahead of prerequisites. Use typed
registered IDs/state instead of `.stdout` parsing across converted groups. Verify any necessary tag selection or
cleanup changes before migrating the associated creation path. For partial failures, specifically check the recorded
[pending-instance and unattached-IGW defects](source-audit.md#3-configuration--structure-mismatches). If they block
cleanup of a tested partial run, fix and cover the smallest affected path: include nonterminal instance states and
delete an unattached IGW by its discovered ID using a verified module argument (or narrowly scoped CLI if needed).
Never make cleanup depend on the old provisioning process's facts or use a blanket reset as the cleanup assertion.

## 3. Build the Molecule scenario and add only measured fixtures

- Run the scenario through the existing harness like every other scenario (no special selection
  handling — a review decision, 2026-12-23):
  [`run_molecule.sh`](../../../test/e2e/run_molecule.sh) → [`run_remote.sh`](../../../test/e2e/run_remote.sh) →
  [`run.sh`](../../../test/e2e/run.sh) → [`entrypoint_molecule.sh`](../../../test/e2e/entrypoint_molecule.sh).
  `EGA_SCENARIOS=evpn_aws_infra/aws_emulator` narrows a run to it; unset or empty runs the whole
  suite including it. `EGA_AWS_EMULATOR_IMAGE` is a required molecule-lane input, treated exactly
  like `EGA_NODE_IMAGE` (a `run.sh` default pointing at the tag `make aws-emulator-image` stamps).
  Remove the standalone runner and its missing-emulator no-op once the harness invocation is verified.
- Put the image recipe in `test/e2e/Dockerfile.aws-emulator` and expose `make aws-emulator-image` using the existing
  container build conventions. Build the latest stock release. When the Molecule lane runs, have `run_remote.sh`'s
  existing `build.sh` step call the target on the lane host if `EGA_AWS_EMULATOR_IMAGE` is unset (the build is cheap
  and the reference will normally be supplied anyway). Forward the resulting local image reference, or the supplied
  prebuilt pullspec, through `run.sh` to the entrypoint on both local and SSH paths. Use the prebuilt image as-is and
  do not fall back to a build if it is unusable. Document that the prebuilt reference must be in the target Podman
  store before a disconnected run; the build path needs network access. A direct `run.sh` invocation uses the supplied
  image reference, so callers can use the same Make target beforehand. The default suite uses no emulator image.
- `entrypoint_molecule.sh` only passes the prepared image reference to the selected scenario; image builds stay
  in the host build phase. Verify AWS CLI v2 and boto3 (in Ansible's controller interpreter) in the pinned CI image
  and bake any missing test dependencies there. Keep Molecule dependency downloads disabled.
- Define the emulator as the scenario's sole Molecule platform. `create` starts a fresh sibling container on the
  existing Podman socket and exposes HTTPS only on a per-run host loopback port. The controller already shares
  the host network namespace via `run.sh`; verify loopback reachability and use the existing host-visible work
  mount for run-private CA, configuration and credentials. `prepare` checks health and emulator identity with
  CLI and SDK before seeding; `converge` and `verify` run the existing lifecycle assertions through the real
  playbooks on localhost, with guarded synthetic inventory. Reuse the entrypoint's writable collection copy and
  `ANSIBLE_COLLECTIONS_PATH`. Replace the standalone runner's host-profile workarounds and global Molecule reset
  with fresh scenario state and one test-local AWS environment for each credential context (ordinary and FIS).
  Keep emulator-only endpoint and credentials, CA verification, metadata disabled, and the identity guard.
- Keep the finalizer in Molecule: `cleanup` runs the independent teardown playbook and asserts resource absence
  while the emulator is still reachable; `destroy` removes only the scenario-owned container and scratch state.
  Verify whether the pinned Molecule version runs both phases after a converge or verify failure. If it stops
  early, the entrypoint invokes the scenario's Molecule cleanup and destroy actions, preserving the original
  exit status and reporting cleanup errors separately. Ensure destroy is attempted even when cleanup fails and
  works after a partial create. Do not run provisioning `idempotence`; test repeated teardown instead. Skip only
  the cloud appliance SSH readiness tasks using `ssh_wait`; keep all EC2/VPN API waits and validations enabled.
- Begin with zero API fixtures. Add a fixture only for a gap reproduced on stock, with an operation, exact selector,
  expected AWS response, observed emulator result and condition for removal. Prefer exercising stock writes, tags,
  filters and deletes. For a response-fidelity gap, use a test-only request-aware EC2 Query adapter: pass through
  unrelated operations to stock, preserve TLS/auth for both legs, and overlay only the missing AWS-shaped response
  fields or states on requests matching the case's actual resource IDs/project. CLI and real boto3/`amazon.aws` still
  exercise serialization, parsing and waiters. Keep provisioning readback adjustments separate from scripted handoff
  and telemetry. Never return a canned success for an unvalidated create/delete; if a core operation cannot run on
  stock, report that extension or alternative needed and the coverage limit instead of calling the lifecycle stock.
- Handoff fixtures may supply missing `Options.TunnelOptions` fields and synthetic PSKs; telemetry fixtures may script
  `VgwTelemetry` transitioning to `UP` or remaining degraded. Test ordered reads only when needed, fail on unexpected
  call/selector mismatches, and keep keys out of output, labels and artifacts. Exercise the real handoff and status
  task entry points; for merge assertions also run the handoff portion of `deploy.yml` through its normal path, stopping
  before appliance mutation. If needed extract the existing handoff play to a shared import; do not duplicate its merge
  expression in the test. Keep using the existing `test/preflight` and `test/ipsec` checks for negative contracts;
  their fake `aws` CLI alone cannot exercise module calls.
- For retryable failures, probe AWS Emulator FIS if suitable: it can inject EC2 `InternalError`, `RequestLimitExceeded`
  or `Unavailable` over a time window. For a deterministic cut point (for example after CGW creation, before VPN
  creation; or after a VPN is created but before provisioning completes), inject an operation-scoped AWS-shaped error.
  Define whether it is one call followed by recovery or persists across SDK retries. Assert the selected failure and
  partial state were reached before cleanup. Bound negative test duration with test-only retry settings or fixture
  behavior; keep the production wait policy. Keep fixture count driven by probe results.

## 4. Verification and completion criteria

| Case | Required observation |
| --- | --- |
| WireGuard | No VPN create; project-tagged VPCs, subnets, IGWs, TGW, attachments, SGs and EC2 instances read back with the baseline settings. Both VPC tables have IGW default and cross-VPC TGW routes; for each on-premises `/32`, workload VPC targets TGW, TGW table targets the infra attachment, and infra VPC targets the appliance's primary ENI. |
| AWS VPN | Run the single-appliance lifecycle and exercise the two-appliance path. One TGW VPN and CGW per appliance, two matching tunnels per VPN, expected tags and pinned options; on-premises `/32` routes in both VPC tables point to the TGW, with no non-VPN static TGW or ENI routes. A second VPN provisioning attempt is refused before any new infrastructure writes. |
| Inventory | A successful run emits parseable inventory through the normal playbook. Cloud appliance SSH address, private BGP IP and any transport endpoint match API readback, and the on-premises hosts and their input vars survive composition. Inspect the actual generated file for no credentials/PSKs. Check file/directory inventory behavior if using the new writer. No fresh output on an aborted run before provisioning completes. |
| Handoff | Match the expected VPN-name set; match CGW IP/ASN and TGW ASN; with tunnel readback in a different order, merge by `inside_cidr`, fill missing fields and preserve configured values. Reject a missing/extra project VPN and a CIDR or ASN mismatch before appliance changes. |
| Status | On the exact expected VPN-name set, the existing assertion requires an aggregate `2 × appliance count` `UP` telemetry entries. Show success, persistent `DOWN` failure, and rejection of an unexpected replacement VPN even if the count is correct. A synthetic `UP` is control-plane coverage only. |
| Independent teardown | Run with only project/region, also with a non-VPN transport selected for a partial VPN run. Verify project VPNs and VPN attachments are gone before deleting dependent resources. Check no remaining active owned instances, CGWs, attachments, TGW, SGs, subnets, IGWs or VPCs (plus additional resources if on the #98 layout). Verify foreign-project resources survive, and second teardown is a successful no-op for mutations. |
| Failure and recovery | Pass the cut-point tests with demonstrably present partial resources, no hidden AWS writes after preflight failure, and actual cleanup before emulator shutdown. Reprovision the cleaned project once to show recovery. Capture a useful failure message without secret-bearing task results. |

Run `make check OFFLINE=1 USE_IMAGE=0` in the linked worktree and an installed collection smoke of the normal entry
points. For the harness migration, run the opt-in lane with a pre-staged image on the disconnected substrate and
check pullspec forwarding through both local and SSH paths. Exercise the `run_remote.sh` build step on a connected
host with no pullspec, the default suite without an emulator image, and an explicit request with an unusable prebuilt
reference. Confirm that only the no-pullspec opt-in run invokes `make aws-emulator-image`.
Repeat the opt-in run on the same substrate to catch stale state. Force an unexpected converge or verify failure
and confirm teardown readback precedes emulator removal and the lane still fails. Report stock and fixture-backed
results separately with versions, commands and known gaps. The emulator platform needs no privilege and uses no
cloud credentials; the shared harness uses its existing rootful Podman substrate. Keep the default offline source
gate free of emulator downloads/background services. A release gate or CI infrastructure rollout needs separate
evidence. The migration is complete when each operation above has parity evidence or a documented reason to retain
CLI, and all required cases have executable assertions and reported results.

## Scope boundaries

- Existing-network provisioning (existing subnet selection, multi-AZ lab inputs, private appliance subnets and
  operator-managed TGW/VPN/routing) is a separate redesign. Preserve the topology and input contract on the chosen base.
- Keep PR #98's documentation work separate. If new operator-facing behavior needs documentation, keep it playbook-first,
  use “on-premises appliance” and “cloud appliance,” and link the shipped HA inventory where present. Keep input contracts
  in argument specs and implementation details in excluded `DEVELOPMENT.md`; leave `docs/design.md` unchanged.
- Leave cloud workload validation and VPN key rotation to their existing work. This lane checks AWS API behavior and
  orchestration. WireGuard remains dev/test; production AWS VPN qualification, real-AWS multihoming, live appliance
  forwarding, SSH readiness, IAM-policy enforcement and Direct Connect need their own coverage.

## Measured evidence

All rows measured on 2026-12-23 against the running release (never a pinned version):
AWS Emulator `1.0.1367`, commit `dc9cc800f0b8f8c8904f3e325157074d5517a3c8`, from the `LTS/latest`
package; AWS CLI v2.44.7; ansible-core 2.18.18rc1 with `amazon.aws` 11.4.0 (host) and 11.5.0
(CI image pin, same results); boto3/botocore 1.45.7. Module-return shapes were read live, not
from documentation.

| Area | Expected | Observed | Consequence |
| --- | --- | --- | --- |
| Controller/endpoint smoke | STS account `000000000000` (public-safe: ok — fixed emulator identity) from CLI, boto3 and `amazon.aws` reads through the per-run endpoint, config, credentials file and CA | Works; modules pick up `AWS_CA_BUNDLE` and `AWS_ENDPOINT_URL` from the environment | Play-level `environment:` (plus `AWS_PROFILE: default`, see below) is sufficient plumbing; the role needs no endpoint override |
| TGW route-table lookup (old) | `DescribeTransitGatewayRouteTables` filtered by `transit-gateway-id` returns the default association table | Returns the table, ID and state; `Associations`/`Propagations` members are null | The lookup works; the earlier failing verdict trace's failing assertion was not this lookup |
| TGW route-table lookup (new) | `DescribeTransitGateways[].Options.AssociationDefaultRouteTableId` | Present and equal to the filtered lookup's table; `ec2_transit_gateway_info` exposes `options.association_default_route_table_id` | The migration's lookup; provisioning validates the table ID before writing |
| TGW static routes | `CreateTransitGatewayRoute` to the exact VPC attachment, `SearchTransitGatewayRoutes` exact-match readback | Work; type `static`, state `active`, correct attachment; `RouteAlreadyExists` on conflict (tolerated as before) | CLI retained (no module); routes asserted in the lane |
| VPC route writes/reads | `ec2_vpc_route_table` with `lookup: id`, `purge_routes: false` appends and is idempotent; readback shows IGW/TGW/ENI targets | Work; `association.main` and `vpc-id` filters work; implicit main route tables carry **no tags** | Route assertions scope by VPC ID, not tags; `purge_routes: false` preserves append semantics |
| `ec2_vpc_net` | Creates VPCs | Fails: the module's matching step filters `DescribeVpcs` by `cidr-block`, which the emulator rejects with `InvalidParameterValue` | **VPC creation and attributes stay on the CLI**; on AWS the module works and can replace the CLI when the gap closes |
| Subnets, IGWs, TGW, TGW attachments, security groups | `ec2_vpc_subnet`, `ec2_vpc_igw`, `ec2_transit_gateway`, `ec2_transit_gateway_vpc_attachment`, `ec2_security_group` create with parity | Work, including waits, tags, `map_public`, DNS defaults and append-only SG rules; `purge_rules: false` preserves the default egress | Migrated |
| EC2 instances | `ec2_instance` launches with a public IP, test key, SG and `source_dest_check: false`; `ec2_instance_info` reads addresses and the ENI | Work with `network_interfaces` (the old `network` parameter is deprecated past 2026-12-01) and `state: running` (the default `present` waits only for `instance_exists`, which succeeds while pending) | Migrated; the module's internal waiter needed the explicit `state: running` |
| VPN round trip | CGW create/readback, VPN creation with the full pinned options set, both requested inside CIDRs, outside IPs, PSKs, `IkeVersions`/`DpdTimeout*` readback spelling, tag/state filter fidelity | Works on stock, including `ec2_vpc_vpn_info` module reads, `ec2_transit_gateway_info` ASN discovery and `ec2_vpc_vpn` deletion with attachment drain | The VPN lifecycle stays on the CLI only because `ec2_vpc_vpn.tunnel_options` cannot send the pinned profile; readback assertions run in the lane |
| VPN preflight refusal | A second provisioning run is refused before any mutation | Works; the lane asserts the refusal message and unchanged VPC count | Covered in the lane |
| VPN handoff | Names, CGW IP/ASN, TGW ASN, two tunnels merged by `inside_cidr` with PSKs | Works on stock | Covered in the lane; the module returns snake_case, nested keys lowercase (`value`) |
| VPN tunnel status | `VgwTelemetry` reaches `UP` | **Not representable on stock**: tunnels are created `DOWN` ("IPSEC IS DOWN") and no API flips them (source-checked) | The lane covers the failure path with bounded retries (`evpn_aws_vpn_status_retries`/`_delay`); the `UP` path needs a telemetry fixture or a live lane |
| Teardown | Tag-filtered discovery per resource type; VPN checks for every transport | Works, except `DescribeTransitGatewayVpcAttachments` rejects `tag:*` filters | Teardown scopes attachments by the project TGW IDs (fixture-free); also correct on AWS |
| Deleted VPN connections | Inside CIDRs are released on deletion (AWS behavior) | **Never released**: `CreateVpnConnection` rejects a CIDR any deleted connection still holds | The injected-failure case uses fresh inside CIDRs; same-CIDR reprovisioning after teardown is not representable on stock |
| Failure injection | FIS `aws:fis:inject-api-internal-error` fails targeted operations for a role's credentials | Works: the experiment role needs trust for `fis.amazonaws.com`, an `ec2:InjectApiError` grant scoped by `ec2:FisActionId` and `ec2:*` for the provisioning calls; the fault is live after a reporting call (get-experiment) settles it; boto3 refuses a profile together with session-token environment variables, so the lane writes the assumed-role credentials to a scratch profile file | The deterministic cut point is `CreateVpnConnection`; provisioning under the role reaches it and stops there |
| Standalone Molecule phase environment | Phase processes inherit a clean credential context | The standalone run inherited an exported `AWS_PROFILE`; unset `ANSIBLE_COLLECTIONS_PATH` interpolated to `None` in shared config | The standalone lane pins the ordinary profile and supplies the collections path. Recheck under the CI entrypoint before carrying those overrides forward. |

## AWS Emulator lifecycle lane

The lane now runs through the existing molecule harness:
[`run_molecule.sh`](../../../test/e2e/run_molecule.sh) →
[`run_remote.sh`](../../../test/e2e/run_remote.sh) →
[`run.sh`](../../../test/e2e/run.sh) →
[`entrypoint_molecule.sh`](../../../test/e2e/entrypoint_molecule.sh), like every other scenario:
`EGA_SCENARIOS=evpn_aws_infra/aws_emulator` narrows a run to it, and the no-selector default
suite includes it. `EGA_AWS_EMULATOR_IMAGE` is a required molecule-lane input treated exactly
like `EGA_NODE_IMAGE` (a `run.sh` default pointing at the tag `make aws-emulator-image` stamps);
a run without a usable reference fails in the create phase with an error naming the remedy.

- The emulator image recipe is [`test/e2e/Dockerfile.aws-emulator`](../../../test/e2e/Dockerfile.aws-emulator)
  (latest stock package, never a pinned version), built by `make aws-emulator-image`. When the
  molecule lane runs and `EGA_AWS_EMULATOR_IMAGE` is unset, `run_remote.sh`'s build
  step builds it on the lane host (needs network); a supplied prebuilt reference is forwarded
  through `run.sh` and used as-is, with no build fallback — a disconnected run requires the
  reference to be in the target Podman store already. The CI image bakes the scenario's other
  test dependencies (AWS CLI v2, boto3).
- The scenario
  ([`ansible/extensions/molecule/evpn_aws_infra/aws_emulator/`](../../../ansible/extensions/molecule/evpn_aws_infra/aws_emulator/))
  defines the emulator container as its sole Molecule platform: `create` starts it as a sibling
  on the lane host's runtime from the prepared image reference, publishing HTTPS on a per-run
  free host loopback port, with the per-run CA, config and credentials under the host-visible
  work mount; `destroy` removes only that container and scratch state. It then runs the real
  provision/teardown playbooks against a scratch collection copy with synthetic guarded
  inventories: WireGuard (provision → full readback → generated-inventory assertions →
  teardown twice → emptiness), AWS VPN (provision → VPN/tunnel/route assertions → reprovision
  refusal → handoff → bounded status failure → teardown → emptiness) and the FIS-injected
  `CreateVpnConnection` failure (partial state → unchanged inventory → teardown with a minimal
  non-VPN inventory → emptiness). The cloud appliance SSH readiness waits (tag `ssh_wait`) are
  the only skipped tasks. Its README records the run contract.
- Finalizing stays inside Molecule: `prepare` proves the emulator identity through the CLI and
  the SDK before seeding; `cleanup` tears both projects down through the real teardown playbook
  and re-asserts emptiness while the emulator is still reachable, on the success path and after
  a failed case (molecule 26.9 runs the failed scenario's cleanup and destroy with
  `destroy=always`, its default). A failing cleanup phase skips that destroy and leaves the
  container for the next run's `create` to remove; the entrypoint adds no handling of its own.
  No provisioning `idempotence`; repeated teardown is tested instead. A release-gate rollout is
  not part of this change: it needs the lane's runtime prerequisites in CI first.
- Not covered here (still open): the status-`UP` path, same-CIDR reprovisioning after teardown,
  `ec2_vpc_net` on the emulator, the `deploy.yml` handoff-merge expression, live appliance
  forwarding and real AWS. WireGuard remains dev/test.

Verified on the branch (2026-12-23, after the review simplifications: no scenario- or
image-special-casing in the lane scripts, the scenario runs in the default suite, and
`EGA_AWS_EMULATOR_IMAGE` is a plain required lane input with a `run.sh` default): the scenario
passes end to end twice on a rerun with a genuinely fresh `create`; a `create` failure still runs
Molecule's cleanup and destroy with no container or scratch leak; `make aws-emulator-image`
builds from the live LTS/latest stream; and a direct `run.sh` invocation with a prebuilt
reference passes the full lifecycle inside the pinned CI image (ansible-core 2.21.4,
amazon.aws 11.5.0, molecule 26.9.0, boto3, AWS CLI v2). The `run_remote.sh` transport around it
(base-image export, local registry, appliance build) is unchanged pre-existing machinery and was
not rerun end to end on the verification host; only its new `make aws-emulator-image` call was
exercised directly.
