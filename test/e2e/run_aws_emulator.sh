#!/usr/bin/env bash
# AWS Emulator lifecycle lane (plans/context/evpn-aws/aws-emulator-provisioning-spec.md).
#
# Builds and owns a local AWS Emulator container, runs the evpn_aws_infra/aws_emulator
# Molecule scenario against it (WireGuard and AWS VPN provisioning → readback → teardown,
# plus a FIS-injected mid-run failure), and always finalizes: both projects are torn down
# through the real teardown playbook, re-checked for emptiness, and the container is
# stopped — also when a case fails, with the two results reported separately.
#
# This lane runs on the host, not the CI image's VM substrate: it needs docker, network
# access to build the emulator image (always the latest package; never a pinned version),
# the AWS CLI v2 on PATH or ~/.local/bin, molecule, and a Python with boto3 for the
# amazon.aws modules (the interpreter ansible-playbook runs under is the one the scenario
# uses). No cloud credentials: the emulator vends its own per-run keys.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
PORT=9593
NAME=ega-aws-emulator
IMG=aws-emulator
SCENARIO=evpn_aws_infra/aws_emulator
SCENARIO_DIR="$ROOT/ansible/extensions/molecule/$SCENARIO"

die() { echo "run_aws_emulator.sh: $*" >&2; exit 2; }

command -v docker >/dev/null || die "docker is required (the emulator runs in a container)"
docker info >/dev/null 2>&1 || die "docker is not usable: $(docker info 2>&1 | tail -1)"
command -v molecule >/dev/null || export PATH="$HOME/.local/bin:$PATH"
command -v molecule >/dev/null || die "molecule is required (see Dockerfile.ci's pinned version)"
command -v aws >/dev/null || export PATH="$HOME/.local/bin:$PATH"
command -v aws >/dev/null || die "the AWS CLI v2 is required (the role's VPN calls use it)"
python3 -c 'import boto3' >/dev/null 2>&1 || die "boto3 is required in the ansible-playbook interpreter"
command -v curl >/dev/null || die "curl is required for the emulator health check"

# ── Emulator container (latest package, telemetry off, loopback only) ──────────
build_ctx=$(mktemp -d /tmp/ega-aws-emulator-build.XXXXXX)
trap 'rm -rf "$build_ctx"' EXIT
cat > "$build_ctx/Dockerfile" <<'EOF'
FROM public.ecr.aws/amazonlinux/amazonlinux:2023-minimal
ARG TARGETARCH
RUN case "$TARGETARCH" in arm64) a=aarch64 ;; amd64) a=x86_64 ;; *) exit 1 ;; esac \
    && curl -fsSLo /tmp/aws-emulator.rpm \
       "https://downloads.aws.com/aws-emulator/packages/aws-emulator/LTS/latest/aws-emulator-$a.rpm" \
    && rpm -i /tmp/aws-emulator.rpm && rm /tmp/aws-emulator.rpm \
    && mkdir -p /home/emulator && chown 1000 /home/emulator
USER 1000
ENV HOME=/home/emulator
ENV PATH=/opt/aws-emulator/bin:$PATH
EXPOSE 9297
ENTRYPOINT ["aws-emulator", "-b", "0.0.0.0"]
EOF
docker image inspect "$IMG" >/dev/null 2>&1 || docker build -t "$IMG" "$build_ctx"

mkdir -p "$HOME/.aws/emulator/$PORT"
docker network create ega-aws-emulator >/dev/null 2>&1 || true
docker rm -f "$NAME" >/dev/null 2>&1 || true
# Same port on both sides: the emulator writes its port into its config and credentials.
docker run -d --rm --name "$NAME" --network ega-aws-emulator \
  --cap-drop ALL --security-opt no-new-privileges --read-only \
  --user "$(id -u):$(id -g)" -e EMULATOR_TELEMETRY=off \
  -p "127.0.0.1:$PORT:$PORT" \
  -v "$HOME/.aws/emulator/$PORT:/home/emulator/.aws/emulator/$PORT" \
  "$IMG" -p "$PORT" >/dev/null

for _ in $(seq 60); do
  curl -sf --cacert "$HOME/.aws/emulator/$PORT/ca.pem" "https://127.0.0.1:$PORT/__admin/health" >/dev/null && break
  sleep 1
done
curl -sf --cacert "$HOME/.aws/emulator/$PORT/ca.pem" "https://127.0.0.1:$PORT/__admin/health" >/dev/null \
  || die "the emulator did not become healthy on port $PORT"

# The per-run environment the scenario phases and child playbooks need. Keep real AWS
# credentials out: a request signed with anything but this run's keys is refused.
cat > "$HOME/.aws/emulator/$PORT.env" <<EOF
export AWS_ENDPOINT_URL=https://127.0.0.1:$PORT
export AWS_SHARED_CREDENTIALS_FILE=$HOME/.aws/emulator/$PORT/emulator_credentials
export AWS_CONFIG_FILE=$HOME/.aws/emulator/$PORT/config
export AWS_EC2_METADATA_DISABLED=true
export AWS_REGION=us-west-2
export AWS_DEFAULT_REGION=us-west-2
export AWS_CA_BUNDLE=$HOME/.aws/emulator/$PORT/ca.pem
export AWS_PAGER=""
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE AWS_DEFAULT_PROFILE \\
      AWS_WEB_IDENTITY_TOKEN_FILE AWS_ROLE_ARN AWS_ROLE_SESSION_NAME AWS_CONTAINER_CREDENTIALS_RELATIVE_URI \\
      AWS_CONTAINER_CREDENTIALS_FULL_URI AWS_CONTAINER_AUTHORIZATION_TOKEN
EOF
# shellcheck disable=SC1090  # the path is run-specific (the emulator writes it per start)
. "$HOME/.aws/emulator/$PORT.env"
account=$(aws sts get-caller-identity --query Account --output text)
[ "$account" = "000000000000" ] || { docker rm -f "$NAME" >/dev/null; die "expected the emulator account, got $account"; }  # public-safe: ok — fixed emulator account

# ── Scenario ───────────────────────────────────────────────────────────────────
# Molecule and ansible write ephemeral state relative to the project, and the
# provisioning post-task writes a generated inventory: run from a writable copy.
work=$(mktemp -d /tmp/ega-aws-emulator.XXXXXX)
cp -a "$ROOT/ansible" "$work/ansible"
export EGA_AWS_EMULATOR_REQUIRED=1
export EGA_AWS_EMULATOR_SCENARIO_DIR="$SCENARIO_DIR"
export EGA_AWS_EMULATOR_FINALIZE_DIR="$work"
# The ansible-compat runtime behind molecule exports an unset ANSIBLE_COLLECTIONS_PATH
# as the literal "None", hiding the installed collections from the phase playbooks.
export ANSIBLE_COLLECTIONS_PATH="${ANSIBLE_COLLECTIONS_PATH:-$HOME/.ansible/collections:/usr/share/ansible/collections}"

cd "$work/ansible"
# Molecule keeps scenario state under ~/.ansible/tmp across runs, which would skip
# the prepare phase against the fresh emulator this run just started.
PATH="$HOME/.local/bin:$PATH" molecule reset -s "$SCENARIO" >/dev/null 2>&1 || true
status=0
molecule test -s "$SCENARIO" || status=$?

# ── Finalize (always): teardown re-check + container stop ──────────────────────
# shellcheck disable=SC1090  # re-read after the scenario: molecule phases may alter it
. "$HOME/.aws/emulator/$PORT.env"
finalize=0
ansible-playbook -i localhost, -c local "$SCENARIO_DIR/finalize.yml" || finalize=$?

if [ "$status" -ne 0 ] || [ "$finalize" -ne 0 ]; then
  echo "run_aws_emulator.sh: scenario rc=$status finalize rc=$finalize" >&2
  exit 1
fi
echo "run_aws_emulator.sh: scenario and finalize both clean"
