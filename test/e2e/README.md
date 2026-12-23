# Emulated EVPN end-to-end lane (CORENET-7508)

This lane deploys the on-prem appliance, relay and an emulated workload as a three-AS BGP
EVPN fabric and validates control-plane and data-plane behavior, using the collection's
own `playbooks/deploy.yml` as the thing under test. It is the simulated-topology gate
(L7) described in `plans/context/evpn-aws/pipeline-spec.md` and `ci-bootstrap-spec.md`.

This directory is the **CI lane harness** (despite the `e2e` name): it also hosts the molecule
lane, which reuses the same rootful-target machinery. Both lanes share one core, `run_remote.sh`,
and differ only in the in-container script it runs (`EGA_ENTRYPOINT`).

Entry points, by how they are meant to be run:

- `test/e2e/run.sh` — run **locally, on a rootful host**, with the images already present.
- `test/e2e/run_remote.sh` — the **shared CI core**: from an unprivileged local checkout it builds
  and runs a lane on a target over SSH (and, with no target, locally for convenience). Called
  directly it runs the e2e lane (backward compatible); the named wrappers below just set the lane.
- `test/e2e/run_e2e.sh` / `test/e2e/run_molecule.sh` — thin wrappers over `run_remote.sh` selecting
  the e2e or molecule lane. A Prow status then reads `e2e` / `molecule`. The molecule wrapper also
  skips the EE build (molecule drives the role with the CI image's own ansible, not the shipped EE).

All are runner-agnostic — the same scripts work under a Prow test step or a GitHub Actions
VM; the runner only provides env and collects artifacts.

The e2e entrypoint discovers all `scenarios/*.env` definitions by default, in filename
order. Set `EGA_SCENARIOS` to comma-separated names to select scenarios and their order
(a single name selects just that scenario):

```bash
sudo EGA_SCENARIOS=emulated test/e2e/run.sh
```

Each scenario defines its topology, inventory and ordered playbook sequence. Scenarios
run sequentially with separate work/artifact subdirectories and containerlab names
(`ega-<scenario>`). A failed scenario is cleaned up in `full` mode; later scenarios still
run, and the lane fails if any scenario fails. Both runners forward `EGA_SCENARIOS` and
`EGA_STAGE`; scenario iteration and topology selection stay inside the entrypoint.
`deploy` and `destroy` require exactly one explicitly selected scenario; discovery and
multi-scenario runs must use the default `full` lifecycle.

## CORENET-7502 coverage boundary

The `multihoming` scenario runs the collection's normal deploy playbook for
both appliances and both relays, discovers the kind workload VTEPs, then runs the multihoming
assertions. Run the emulated baseline and multihoming scenarios in the shared lane with:

```bash
EGA_SCENARIOS=emulated,multihoming test/e2e/run_remote.sh
```

For image exports on a host with a small `/tmp`, set `TMPDIR=/var/tmp` before
invoking the remote runner.

The CI topology emulates the upstream DVS/edge segment with a VLAN-aware Linux bridge
and a VLAN trunk. The edge side terminates one 802.3ad bond with one member toward each
appliance; each appliance contributes one link through its own single-member 802.3ad
bond. This follows the FRR EVPN-MH test topology and models the shared edge actor without
pretending that a plain Linux bridge implements vendor-specific MLAG.
Both appliances run FRR EVPN-MH with the same numeric discriminator and system MAC,
which produces the shared Type-3 ESI. Both appliance modes use one fixed-VNI VXLAN
device per stretch, attached to the shared bridge as an access port;
this avoids requiring the SVD-only NetworkManager/nmstate attributes. The kind workload
uses the production stretch (VLAN 100, VNI 10100).

The lane checks the following behavior.

- both edge links in one LACP aggregator and a shared Ethernet Segment with a common
  anycast gateway IP/MAC;
- live BFD between each appliance and both relays, and receipt of peer Type-1 and Type-4
  routes over eBGP through the relays;
- DF election with equal preferences and takeover after the access link alone
  goes down. Appliance A keeps its BGP and BFD sessions with both relays and
  withdraws its Type-1 Ethernet A-D per-ES route, leaving appliance B as the
  sole active EVPN next hop for the edge MAC;
- DF takeover after the appliance uplink goes down, FRR requests access
  protodown, and the test then disconnects the access link and stops FRR;
- the surviving appliance's Type-2 advertisement for the edge-host MAC and
  zero-loss VXLAN traffic initiated from each side after convergence;
- recovery after both link failures and an abrupt FRR container restart. The
  edge LACP bundle regains both members, the workload receives the restored
  appliance's Type-2 route for the edge MAC, and both VTEPs become active next hops.

The outage test leaves the management link up for restoration. The lab veth
does not enforce protodown, so the test checks FRR's request before bringing
the access link down explicitly. Access-link withdrawal on production NICs,
physical power loss, cable pulls, and NSX/DVS behavior need separate validation.
Flood suppression on a supported FRR payload is also a separate qualification
step. [Upstream FRR split-horizon work](https://github.com/FRRouting/frr/pull/23741)

The scenario uses distinct appliance ASNs and two relays. The earlier appliance plan proposed a shared ASN with direct iBGP or
`allowas-in`. With unique ASNs, the relays preserve the original VTEP next hops and
neither appliance needs a direct peer session or relaxed AS-path loop checks.

## CORENET-7503 end-to-end HA

The `multihoming` scenario connects a multihomed pair of appliances and a shared LACP
edge to two EVPN relays. The relays reach OVN-Kubernetes and FRR-K8s through the
emulated transit gateway. The production playbook discovers the workload VTEPs
from Kubernetes and checks the sessions to both relays before the outage test.

The transit gateway carries VXLAN directly between the appliances and kind VTEPs.
The test disconnects each relay's fabric link in turn and checks that BFD detects
the outage on both appliances and every kind speaker. Each appliance must retain
the other's Type-1 and Type-4 routes through the surviving relay, and the probe's kind speaker must
retain both appliance next hops. The test requires zero packet loss in each
direction between the edge and the production pod after convergence. It restores
the relay's link and waits for its EVPN prefixes to return before the next outage. The scenario also runs the appliance and access-link failure
checks described above. The separate `kind` scenario remains the single-appliance
WireGuard baseline with a real workload.

```bash
sudo EGA_SCENARIOS=multihoming test/e2e/run.sh
```

## Layout

```text
test/
  ansible/                test-only collection (network.evpn_gateway_test): on-prem and AWS VPN sim roles + playbooks; installed into the EE
  e2e/
    run.sh                run a lane locally (rootful): podman run the toolchain image, run ${EGA_ENTRYPOINT}
    run_remote.sh         shared core: against a remote target (or locally): export, ship, build, run
    run_e2e.sh            wrapper: select the e2e lane (entrypoint_e2e.sh)
    run_molecule.sh       wrapper: select the molecule lane (entrypoint_molecule.sh; skips the EE build)
    entrypoint_e2e.sh     iterate scenarios: clab deploy -> scenario playbooks -> teardown
    entrypoint_molecule.sh  molecule in-container steps: test selected scenarios
    topology/
      emulated.clab.yml   the emulated fabric
      kind.clab.yml       single-appliance WireGuard with a kind workload
      multihoming.clab.yml multihomed appliances and dual relays with a kind workload
      ipsec.clab.yml      the IPsec variant (TGW as the AWS VPN endpoint)
    inventory/
      emulated/           e2e Ansible inventory + group_vars for the emulated fabric
      kind/               inventory for the single-appliance kind scenario
      multihoming/        inventory for the combined HA scenario
      ipsec/              multihoming pair over IPsec, with its own stretches and VPN host_vars
    scenarios/            *.env definitions: topology, inventory, ordered playbooks
    kind/                 kind scenario assets: cluster config, setup-cluster.sh, manifests
    ee/                   execution-environment definition + build.sh (make ee-image)

ansible/
  extensions/molecule/    molecule scenarios (collection-mode; run by the molecule lane)
    config.yml            shared driver/provisioner/test_sequence; scenarios inherit it
    evpn_onprem_appliance/           per-role dir
      nm_networking/                 per-task group -> scenario names like evpn_onprem_appliance/nm_networking/default
        resources/        shared create/destroy/prepare/converge/present_environment + deploy_vars/modify_vars
        default/          converge + ownership-reconcile + reboot
        modify/           re-converge a changed config (add/remove stretch, SVI edit)
        teardown/         converge then teardown, assert empty
      validation/         controller-only input validation
    evpn_cloud_infra/
      validation/         controller-only input validation
    deploy/
      validation/         controller-only preflight checks
    resources/validation/ shared input-contract test tasks
```

## run.sh — local, rootful

### Execution model

Everything runs on a host with a real kernel (veth, netns, VXLAN, netfilter), under rootful
podman. The CI image (`Dockerfile.ci`) carries the toolchain — containerlab, Ansible,
pytest, testinfra — so the same image runs the static checks and this lane, the host
installs nothing, and tool versions are pinned in one place. containerlab runs from that
image against the host's podman socket, so the node containers are siblings on the host
runtime and get the host kernel.

`deploy.yml` itself runs from an **execution environment** (`test/e2e/ee/`, built by
`make ee-image`) — the same artifact AAP runs, built from the collection's own EE metadata
so its runtime deps (`wireguard-tools`, `netaddr`, `boto3`) are derived, not hand-pinned.
The toolchain launches it as a sibling container on the host runtime; the toolchain itself
only drives containerlab and (later) the assertions.

`run.sh` expects the CI, EE and appliance node images to be present already; it sets no env
of its own and builds nothing. `run_remote.sh` is what builds and stages those images (below).

### Contract

- `EGA_E2E_IMAGE` — the CI image (`Dockerfile.ci`), which also carries the e2e tools
  (default `localhost/evpn-gateway-appliance-ci:local`, `make`'s tag).
- `EGA_NODE_IMAGE` — node image containerlab instantiates: the appliance `nested-ci` image
  (vfs storage baked in; `make nested-ci-appliance-image`). Default
  `localhost/evpn-appliance-rhel10:nested-ci`; CI overrides with a digest.
- `EGA_EE_IMAGE` — execution environment that runs `deploy.yml` (`make ee-image`; default
  `localhost/evpn-gateway-appliance-ee:local`). Must be in the same (rootful) store the lane uses.
- `EGA_WORK_DIR` — host dir for the lab working files (the clab lab dir, the ephemeral SSH
  keypair, the staged inventory), mounted at the same path on host and in-container so the
  sibling node/EE containers can bind from it (default `/tmp/ega/work`).
- `EGA_ARTIFACT_DIR` — host dir reserved for produced artifacts, out of the checkout (default
  `/tmp/ega/artifact`; Prow sets it to `$ARTIFACTS`). Mounted but **empty for now** — nothing is
  written here until diagnostics/JUnit capture is added (see Testing plan).
- `EGA_SCENARIOS` — comma-separated scenario names, e.g. `emulated,other`; defaults to all
  `scenarios/*.env` definitions. A single name is supported through the same interface.
- `EGA_STAGE` — `full` (deploy + validate + tear down), `deploy` (same but leave the lab up
  for inspection), or `destroy` (tear down a lab left up by `deploy`). Default `full`.
  `deploy` and `destroy` require `EGA_SCENARIOS` to name exactly one scenario explicitly,
  even if discovery would find only one definition. Other combinations fail before any lab changes.
- `EGA_E2E_SRC` — bind a repo checkout over the image's baked `/src` for live dev (default
  unset → use the baked `/src`; the image is the artifact under test in CI).
- `EGA_RUNTIME_SOCK` — host podman socket (default `/run/podman/podman.sock`).
- `EGA_AWS_EMULATOR_IMAGE` — AWS Emulator image for the `evpn_aws_infra/aws_emulator`
  Molecule scenario (molecule lane only; see run_molecule/run_remote headers).
  run_remote.sh builds it on the lane host when the molecule lane runs without a reference,
  and it must be resolvable by the runtime behind `EGA_RUNTIME_SOCK`.

`EGA_E2E_IMAGE`, `EGA_NODE_IMAGE`, `EGA_EE_IMAGE` and `EGA_AWS_EMULATOR_IMAGE` default to the
tags `make` stamps on locally-built images (`make ci-image` / `ee-image` /
`nested-ci-appliance-image` / `aws-emulator-image`), so once you've built them locally you can
run `run.sh` without setting any of those four. CI, where the
images are registry pullspecs/digests, sets them explicitly.

### Usage

The clab node image is the appliance `nested-ci` image (vfs baked in); build it with
`make nested-ci-appliance-image`, which builds the `:ci` parent (CentOS CI base + FRR/node-exporter,
pulled with your registry pull secret) and layers the vfs drop-in. Everything is rootful, so
build into the rootful store and run under `sudo`:

```bash
sudo make ci-image          # localhost/evpn-gateway-appliance-ci:local (Dockerfile.ci)
sudo make ee-image          # localhost/evpn-gateway-appliance-ee:local (the EE that runs deploy.yml)
sudo make nested-ci-appliance-image CONTAINER_AUTH_FILE="$HOME/.docker/config.json" \
    FRR_IMAGE=<frr image>@sha256:<digest>   # the clab node image; FRR with --disable-metrics-auth
sudo test/e2e/run.sh
```

The images above use the default tags, so no image env is needed; override any of
`EGA_E2E_IMAGE` / `EGA_NODE_IMAGE` / `EGA_EE_IMAGE` to point elsewhere.

The toolchain image bakes the repo (`COPY . /src` in `Dockerfile.ci`), so by default the lane
runs exactly what the image carries. For a faster dev loop, set `EGA_E2E_SRC="$PWD"` to bind
your live checkout over the baked `/src` and pick up harness edits (`test/e2e/` — topology,
inventory, `entrypoint.sh`, tests) without rebuilding the toolchain image (`sudo
EGA_E2E_SRC="$PWD" test/e2e/run.sh`). It does **not** affect the collection: `deploy.yml` runs
from `EGA_EE_IMAGE`, so collection edits need `make ee-image`.

Explicitly select one scenario to leave its lab up for inspection with `EGA_STAGE=deploy`,
then tear down that same scenario with `EGA_STAGE=destroy`:

```bash
sudo EGA_SCENARIOS=emulated EGA_STAGE=deploy test/e2e/run.sh
sudo EGA_SCENARIOS=emulated EGA_STAGE=destroy test/e2e/run.sh
```

Each kind-topology scenario's `ega-<scenario>` name is reserved to this lane on
the shared runtime and names both the kind cluster and its podman network — do not
use it for another cluster or network: `destroy` removes both by their exact names,
running or stopped, whatever the work dir's kubeconfig and API state are.

## Transport scenarios

`emulated` runs the WireGuard transport and `ipsec` the IPsec one. The `ipsec` inventory
reuses the physical trunk settings and defines its own stretches and VPN settings.
Its two appliances have ASNs 65044/65045 and VTEPs 10.44.44.1/10.44.44.5, advertising independent /32s.
They share ESI `03:02:65:67:61:00:01:00:00:01`, anycast gateways and
a bonded edge host with one LACP member per appliance. The shared simulator creates one set of VM
namespaces on that edge, .11 in each stretch; the topology's edge SVI keeps .10. The relay (65100)
peers with both ASNs and preserves next hops; the workload (65200) imports both appliance ASNs.
Each appliance has its own VPN connection (two tunnels, public test-only handoffs in `host_vars`).
The TGW runs Libreswan responders and FRR for all four tunnels, with separate infra/workload VPC links.
The customer underlay routes between appliance VTEPs through the lab management network; AWS traffic
crosses IPsec. Health checks reuse the multihoming LACP and recovery checks and delete both TGW Libreswan
connections for appliance A. They require FRR's tunnel-triggered access protodown request with Ethernet links
still up, then disconnect A's access link because the lab veth does not enforce protodown. They reuse the
multihoming checks for convergence to appliance B and zero-loss traffic initiated from each side after
convergence. Cleanup restores the access link and connections in `always`, followed by appliance and tunnel
recovery checks; every wait is bounded. The lane does not prove IKE/ESP proposal compatibility with AWS (the simulator copies
the appliance's), AWS telemetry, NAT-T, rekey or maintenance behavior, ECMP or route
limits, and its Libreswan responder (`uniqueids=no`) can keep an older Child SA until it expires (an hour)
after a tunnel is replaced or torn down. It ends with the product teardown and a check that the appliance's
XFRM policies, states and interfaces are gone, that a rerun retries a failed removal with Libreswan stopped, and
that the removal leaves if_id 1 alone without the role's configuration. `EGA_STAGE=deploy` skips `*.teardown` and `*.teardown_check`
playbooks so the lab stays deployed for inspection.

## run_remote.sh — remote target (or local, no target)

### Execution model

`run_remote.sh` builds on `run.sh`: it just gets everything in place on the target and then
runs `run.sh` there. From an unprivileged local checkout it exports the base images to
tarballs, ships them over SSH, and on the target loads a local registry, builds the appliance
images (and, for the e2e lane only, the EE), and runs `run.sh`. The local side needs no root —
only the target does the rootful work. With no target (`SSH_REMOTE` unset) it does the same export/build/run on this
host, which is then the rootful one.

### Contract

- `SSH_REMOTE` — `user@host` of the target; unset runs everything on this host.
- `SSH_OPTS` — ssh/scp options, word-split (remote only), e.g.
  `-i /path/key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null`.
- `FRR_IMAGE`, `NODE_EXPORTER_IMAGE` — **required**: the appliance's embedded FRR / node-exporter
  payload (CI injects the in-cluster `metallb-frr` / `prometheus-node-exporter` pullspecs; pass
  them explicitly locally).
- `EE_BASE_IMAGE`, `APPLIANCE_BASE_IMAGE` — exported OS bases (default public CentOS Stream 10
  images; CI injects in-cluster pullspecs).
- `CI_IMAGE` — the CI image to ship (default
  `containers-storage:localhost/evpn-gateway-appliance-ci:local`, the local `make ci-image`
  build; CI passes a digest). A bare ref is a `docker://` pullspec; an explicit skopeo transport
  is honored.
- `REGISTRY_AUTH_FILE` — pull secret for the export, used only if present (default the local
  docker config).
- `ARTIFACTS` — local dir the lane's artifacts are collected into (default `/tmp/ega/artifact`;
  Prow sets it). For a remote target they are copied back off the target into it (even on failure);
  `run.sh` makes the artifact dir world-readable on exit so the SSH user can collect it without
  `sudo`. Empty for now — see `EGA_ARTIFACT_DIR` under `run.sh` and the Testing plan.

### Usage

The one image it needs locally is the CI image (which carries the export tooling and bakes the
repo), so build it rootless and point the script at the target:

```bash
make ci-image               # localhost/evpn-gateway-appliance-ci:local, rootless
SSH_REMOTE=user@vm \
SSH_OPTS="-i /path/key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null" \
FRR_IMAGE=<ocp frr> NODE_EXPORTER_IMAGE=<ocp node-exporter> \
REGISTRY_AUTH_FILE="$HOME/.docker/config.json" \
test/e2e/run_remote.sh
```

The remote must be provisioned with `podman`, `skopeo` and `make`, `podman.socket` enabled, and
passwordless `sudo`; the script installs nothing on it.

For convenience and testing it can also run with **no target** (`SSH_REMOTE` unset), doing the
same export/build/run entirely on this host. That path is rootful, so build into the rootful
store and run under `sudo`:

```bash
sudo make ci-image
sudo env FRR_IMAGE=<ocp frr> NODE_EXPORTER_IMAGE=<ocp node-exporter> \
    REGISTRY_AUTH_FILE="$HOME/.docker/config.json" \
    test/e2e/run_remote.sh
```

## Molecule lane

The Molecule lane tests role behavior in isolation. The on-prem networking scenarios cover
idempotence, ownership reconciliation, teardown, and persistence across reboot. The FRR scenario
covers first startup, live configuration changes, unchanged redeploys, drift correction,
invalid configuration, and reload retries. The validation scenarios check appliance and relay
input contracts through both role entry points, including partial inventories and invalid values.
A separate deploy scenario checks preflight failure handling. All three run controller-only,
without provisioning targets.

`run_molecule.sh` reuses `run_remote.sh` and selects `entrypoint_molecule.sh`.

Because live networking needs a real kernel (vxlan/bridge netlink) and a privileged systemd container,
the lane cannot create its instance from the nested, rootless Prow container — same constraint as e2e.
The Molecule Podman driver runs the appliance image as a sibling container over the rootful
Podman socket mounted in the CI image. The networking scenarios check devices, SVI IPs,
self-VLANs, `neigh_suppress`, ownership, and teardown. The FRR scenario checks running and
saved configuration and verifies that configuration changes keep the same service invocation
and BGP process.

```bash
# Same invocation shape as e2e; the wrapper only selects the lane.
SSH_REMOTE=user@vm SSH_OPTS="..." \
FRR_IMAGE=<ocp frr> NODE_EXPORTER_IMAGE=<ocp node-exporter> \
test/e2e/run_molecule.sh
```

Scenarios live under `ansible/extensions/molecule/` (see the Layout above). Set `EGA_SCENARIOS`
to one nested path or a comma-separated list, for example
`EGA_SCENARIOS=evpn_onprem_appliance/nm_networking/default,evpn_onprem_appliance/nm_networking/modify`.
Unset or empty runs all scenarios. The Molecule lane does not use `EGA_STAGE`.

### AWS Emulator scenario (`evpn_aws_infra/aws_emulator`)

Controller-only AWS lifecycle lane against a local [AWS
Emulator](https://docs.aws.amazon.com/emulator/latest/userguide/what-is-service.html): no
appliance container, no cloud credentials. Its sole Molecule platform is the emulator container
itself — `create` starts it as a sibling on the lane host's runtime from `EGA_AWS_EMULATOR_IMAGE`
and publishes HTTPS on a per-run host loopback port; `destroy` removes it and the per-run scratch
state. `cleanup` tears both test projects down through the real teardown playbook and re-asserts
emptiness on the success path and after a failed case (molecule runs cleanup+destroy on failure).

```bash
# run_remote.sh builds the emulator image on the lane host (needs network):
EGA_SCENARIOS=evpn_aws_infra/aws_emulator FRR_IMAGE=<frr> NODE_EXPORTER_IMAGE=<ne> \
test/e2e/run_molecule.sh

# Disconnected / prebuilt: the reference must already be in the target Podman store
# (build it there first with `make aws-emulator-image`); no build fallback exists:
EGA_SCENARIOS=evpn_aws_infra/aws_emulator EGA_AWS_EMULATOR_IMAGE=localhost/aws-emulator:latest \
FRR_IMAGE=<frr> NODE_EXPORTER_IMAGE=<ne> test/e2e/run_molecule.sh
```

The scenario seeds a FIS experiment that fails `CreateVpnConnection` mid-provisioning and
requires teardown of the partial state with only project and Region. The appliance SSH readiness
waits (tag `ssh_wait`) are the only skipped tasks. Its README records the measured emulator gaps.

The `deploy/teardown` scenario deploys the on-prem appliance and relay, then
invokes the shipped teardown playbook twice. An inventory-only workload peer
supplies the relay's BGP input; no workload VTEP is deployed or torn down. It checks absent
WireGuard and deployment networking, preservation of unrelated resources, and a
minimal live/saved FRR configuration with stable service and BGP process identity.
The second teardown must leave this baseline unchanged and report only FRR's
mandatory live reconciliation as changed. Monitoring and fabric connectivity
qualification are outside this scenario.

## Status

Deploy + the collection's health check pass end to end: three-AS eBGP, Type-2/3 exchange,
and bidirectional L2 reachability across the fabric. Still to add: explicit pytest
assertions (Type-2/3, BUM, isolation) and the Prow/CI job wiring (cross-repo).

## Testing plan (not yet built)

**What goes where.** The production collection's `health_check.yml` playbook calls the
relay and appliance roles' `health_check` entry points (FRR running, BGP Established,
received EVPN prefixes on the relay, remote VTEPs per VNI on the appliance, and
WireGuard or IPsec state when selected); it ships and runs in AAP too. Workload-side and
simulated-host reachability checks stay in the test collection.
`pytest` (`test/e2e/tests/`) is the CI gate for
what shouldn't live in a shipped health check: negative/isolation tests, independent
verification (don't grade a deploy by replaying its own health check), harness-only probes
(tcpdump/scapy, MSS/MTU), and JUnit evidence mapped to the Jira criteria. pytest runs in the
toolchain (not the EE), against the live fabric, via testinfra's podman backend over the
mounted socket. A `conftest.py` reads the same inventory/`group_vars` the deploy used so
tests and deploy can't drift.

**Scenarios.** Some assertions need a different deploy config (internet vs direct underlay,
MSS on/off, isolation model). A scenario = base `group_vars/all.yml` + a thin overlay of
deltas (`scenarios/<name>.yml`, applied as extra-vars), plus a topology variant selected
by its `scenarios/<name>.env` definition. The same scenario file drives both the deploy
vars and the test expectations. A full deploy costs minutes, so tests are grouped by
scenario: deploy once per scenario, run its tests, tear down (fresh topology each time for
EVPN-state isolation).

**Orchestration.** CI calls `run.sh` once; the runner only sets env and collects artifacts.
`entrypoint_e2e.sh` calls `run_scenario` for every selected `scenarios/<name>.env`, with a
fresh deploy and cleanup per scenario in `full` mode. `EGA_SCENARIOS=emulated` narrows a run
for local iteration without a separate single-scenario interface. Add scenario definitions
as new assertions land; pytest fixtures and per-scenario JUnit evidence remain future work.

## Deferred (tracked, not covered yet)

- Internet-mode MTU enforcement and MSS clamping: the roles implement no nftables/MSS
  tasks today; the assertions land under CORENET-7514, which implements the clamp. This
  lane provides the internet-mode (WireGuard) topology hook.
- VNI isolation: the appliance currently routes between tenant subnets; the isolation
  test will be authored as `xfail` pending an isolation-model decision.
