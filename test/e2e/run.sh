#!/usr/bin/env bash
# Runner-agnostic entry point for the CORENET-7508 emulated EVPN e2e lane.
#
# Run this on any host that has a container runtime and a real kernel
# (kernel networking: veth, netns, VXLAN, netfilter). It launches the pinned toolchain
# image, which brings up the containerlab topology and runs the collection's deploy.yml +
# health check against the nodes, using EGA_WORK_DIR for its working files. No runner-specific
# logic lives here: Prow and a GitHub Actions VM both just set the env below, call this,
# and collect artifacts. See test/e2e/README.md.
#
#   EGA_E2E_IMAGE     pinned toolchain image (the CI image, Dockerfile.ci)  [default: localhost/evpn-gateway-appliance-ci:local]
#   EGA_NODE_IMAGE    node image clab instantiates (the appliance nested-ci image, vfs baked in;
#                     CI overrides with a digest)  [default: localhost/evpn-appliance-rhel10:nested-ci]
#   EGA_EE_IMAGE      execution environment that runs deploy.yml (make ee-image)  [default: localhost/evpn-gateway-appliance-ee:local]
#   EGA_WORK_DIR      host dir for the lab working files (clab lab dir, keys, inventory);
#                     mounted at the same path on host and in-container  [default: /tmp/ega/work]
#   EGA_ARTIFACT_DIR  host dir for produced artifacts (reserved; nothing is written here yet);
#                     out of the checkout, Prow sets this to $ARTIFACTS  [default: /tmp/ega/artifact]
#   EGA_SCENARIOS     comma-separated scenario names; entrypoint discovers all by default
#   EGA_STAGE         full (deploy+validate+teardown) | deploy (leave up) | destroy  [default: full]
#                     e2e deploy/destroy require one explicit EGA_SCENARIOS name
#   EGA_AWS_EMULATOR_IMAGE
#                     AWS Emulator image for the evpn_aws_infra/aws_emulator Molecule
#                     scenario (molecule lane; the e2e lane ignores it). run_remote.sh
#                     builds it on the target with `make aws-emulator-image` when the
#                     molecule lane runs and no reference is supplied (needs network);
#                     a supplied reference is used as-is and must already be resolvable
#                     by the target's runtime (a prebuilt image in its store for a
#                     disconnected run) — there is no build fallback.
#                     [default: localhost/aws-emulator:latest, the tag make stamps]
#   EGA_E2E_SRC       bind this repo checkout over the image's baked /src for live dev of the
#                     harness (topology/inventory/entrypoint/tests) — NOT the collection,
#                     which comes from EGA_EE_IMAGE. (default: unset -> use the baked /src)
set -euo pipefail

EGA_E2E_IMAGE="${EGA_E2E_IMAGE:-localhost/evpn-gateway-appliance-ci:local}"
EGA_NODE_IMAGE="${EGA_NODE_IMAGE:-localhost/evpn-appliance-rhel10:nested-ci}"
EGA_EE_IMAGE="${EGA_EE_IMAGE:-localhost/evpn-gateway-appliance-ee:local}"
EGA_WORK_DIR="${EGA_WORK_DIR:-/tmp/ega/work}"
EGA_ARTIFACT_DIR="${EGA_ARTIFACT_DIR:-/tmp/ega/artifact}"
EGA_SCENARIOS="${EGA_SCENARIOS:-}"
EGA_STAGE="${EGA_STAGE:-full}"
EGA_AWS_EMULATOR_IMAGE="${EGA_AWS_EMULATOR_IMAGE:-localhost/aws-emulator:latest}"
# The in-container script this lane runs. Defaults to the e2e entrypoint so a direct call
# (and the live Prow wiring) stays unchanged; run_molecule.sh sets entrypoint_molecule.sh.
EGA_ENTRYPOINT="${EGA_ENTRYPOINT:-entrypoint_e2e.sh}"

engine="$(command -v podman || command -v docker)"

# The toolchain image bakes the repo at /src (COPY . /src). For local dev, set EGA_E2E_SRC to
# the checkout to bind-mount it over the baked /src and iterate without rebuilding the image.
src_mount=()
if [ -n "${EGA_E2E_SRC:-}" ]; then
	src_mount=(-v "${EGA_E2E_SRC}:/src:ro,Z")
fi

# This lane needs ROOTFUL podman: it loads kernel modules (vxlan, wireguard), creates
# netns/VXLAN/netfilter state, and runs privileged systemd nodes. Run it under sudo.
# The container runtime's API socket is mounted into the toolchain image so containerlab
# creates the node containers as SIBLINGS on this host's runtime (not nested), giving
# them the host kernel.
EGA_RUNTIME_SOCK="${EGA_RUNTIME_SOCK:-/run/podman/podman.sock}"
if [ "$(id -u)" != 0 ]; then
	echo "error: this lane requires rootful podman; re-run under sudo" >&2
	exit 1
fi
if [ ! -S "$EGA_RUNTIME_SOCK" ]; then
	echo "error: podman API socket not found at $EGA_RUNTIME_SOCK" >&2
	echo "  enable it: systemctl enable --now podman.socket" >&2
	echo "  or set EGA_RUNTIME_SOCK to its path" >&2
	exit 1
fi

# Host kernel modules for the kind scenario: openvswitch for ovs-vswitchd,
# br_netfilter for the route advertisements, xt_comment for containerlab's
# bridge post-deploy nft rules (el10 ships it in kernel-modules-extra, which
# the CI host does not preinstall). The packages must come from the host's
# own repos — the toolchain container cannot install host-kernel modules.
if [ "${EGA_ENTRYPOINT:-entrypoint_e2e.sh}" = entrypoint_e2e.sh ]; then
	echo ">> host module prep: kernel $(uname -r)"
	# openvswitch may already be satisfied (hiding the need), so probe both
	# modules before deciding to install.
	if ! modprobe openvswitch 2>/dev/null || ! modprobe xt_comment 2>/dev/null; then
		dnf install -y "kernel-modules-core-$(uname -r)" "kernel-modules-extra-$(uname -r)"
	fi
	modprobe openvswitch
	modprobe br_netfilter 2>/dev/null || true
	modprobe xt_comment
fi

mkdir -p "$EGA_WORK_DIR" "$EGA_ARTIFACT_DIR"
# containerlab runs in this container but creates the node containers as siblings on the
# host. To wire their veths it needs to see the nodes' host PIDs (--pid=host) and share
# the netns directory (the "containerlab in a container" requirement). The work dir is
# also mounted at the SAME path inside and on the host, because topology bind sources (e.g.
# the SSH key) are resolved by the host runtime, not inside this container.
mkdir -p /run/netns

rc=0
"$engine" run --rm --privileged --net=host --pid=host --user 0 \
	-v "$EGA_RUNTIME_SOCK:$EGA_RUNTIME_SOCK" \
	-v /run/netns:/run/netns:rshared \
	"${src_mount[@]}" \
	-v "$EGA_WORK_DIR:$EGA_WORK_DIR:Z" \
	-v "$EGA_ARTIFACT_DIR:$EGA_ARTIFACT_DIR:Z" \
	-e "EGA_NODE_IMAGE=$EGA_NODE_IMAGE" \
	-e "EGA_EE_IMAGE=$EGA_EE_IMAGE" \
	-e "EGA_SCENARIOS=$EGA_SCENARIOS" \
	-e "EGA_RUNTIME_SOCK=$EGA_RUNTIME_SOCK" \
	-e "EGA_WORK_DIR=$EGA_WORK_DIR" \
	-e "EGA_ARTIFACT_DIR=$EGA_ARTIFACT_DIR" \
	-e "EGA_STAGE=$EGA_STAGE" \
	-e "EGA_AWS_EMULATOR_IMAGE=$EGA_AWS_EMULATOR_IMAGE" \
	-w /src/test/e2e \
	"$EGA_E2E_IMAGE" ./"$EGA_ENTRYPOINT" || rc=$?

# The lane runs as root, so anything written to the artifact dir is root-owned. Make it
# world-readable (and dirs traversable) so an unprivileged caller -- e.g. run_remote.sh's SSH
# user copying artifacts back off the target -- can collect it. Run regardless of the lane's
# exit so failure artifacts are collectable too.
chmod -R a+rX "$EGA_ARTIFACT_DIR" 2>/dev/null || true
exit "$rc"
