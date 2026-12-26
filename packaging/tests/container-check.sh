#!/usr/bin/env bash
# Takes a finished CFAB deb through its life on one Ubuntu release, each case in a fresh container.
# Prints one PASS or FAIL line per case; a case that cannot run is a failure. Needs Docker, runs
# nothing on the host's package manager, and removes every container it starts.
#
# Usage: container-check.sh --deb NEW.deb --older-deb OLD.deb --release 22.04|24.04|26.04 [--cases C1,C2,...]
# CONTAINER_CHECK_VERBOSE=1 also prints every check of a passing case.

set -uo pipefail

die() { echo "error: $*" >&2; exit 2; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL=cfab-packaging
ALL_CASES=(C1 C2 C3 C4 C5 C7 C8 C9 C10)
declare -A BASES=(
  [22.04]=ubuntu:22.04@sha256:74b12b11ffa550fba1929ad4d8d16533c34f6612728469671afba1b03b66881c
  [24.04]=ubuntu:24.04@sha256:2198e4c65076e9cb0b3d695219df667c0e3b0072da64ca3c2648aca17dcecaf5
  [26.04]=ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd
)
declare -A TITLES=(
  [C1]="terminal install" [C2]="offline" [C3]="setup fails" [C4]="no invoking account" [C5]="second account"
  [C7]="upgrade" [C8]="over the old numbering" [C9]="removal" [C10]="CLI surface and start-up"
)

NEW=""; OLD=""; RELEASE=""; CASES=("${ALL_CASES[@]}")
while [[ $# -gt 0 ]]; do
  case "$1" in
    --deb) NEW="${2:-}"; shift 2 ;;
    --older-deb) OLD="${2:-}"; shift 2 ;;
    --release) RELEASE="${2:-}"; shift 2 ;;
    --cases) IFS=, read -r -a CASES <<<"${2:-}"; shift 2 ;;
    *) die "unknown option: $1" ;;
  esac
done
[[ -f "$NEW" && -f "$OLD" ]] || die "--deb and --older-deb must name existing files"
[[ -n "${BASES[$RELEASE]:-}" ]] || die "--release must be 22.04, 24.04 or 26.04"
for c in "${CASES[@]}"; do [[ -n "${TITLES[$c]:-}" ]] || die "unknown case: $c"; done
docker info >/dev/null 2>&1 || die "the Docker daemon is not reachable"

NEW="$(cd "$(dirname "$NEW")" && pwd)/$(basename "$NEW")"
OLD="$(cd "$(dirname "$OLD")" && pwd)/$(basename "$OLD")"
NEW_V="$(dpkg-deb -f "$NEW" Version)"; OLD_V="$(dpkg-deb -f "$OLD" Version)"
DEPENDS="$(dpkg-deb -f "$NEW" Depends)"
RECOMMENDS="$(dpkg-deb -f "$NEW" Recommends | tr -d ' ' | tr ',' ' ')"

CONTAINERS=()
WORK="$(mktemp -d)"
cleanup() {
  if [[ ${#CONTAINERS[@]} -gt 0 ]]; then docker rm -f "${CONTAINERS[@]}" >/dev/null 2>&1 || true; fi
  rm -rf "$WORK"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# What a container needs from packaging/tests is copied, never mounted from the checkout.
mkdir -p "$WORK/check" "$WORK/debs" "$WORK/image"
cp "$HERE/container-cases.sh" "$HERE/cli-smoke.sh" "$WORK/check/"
cp -R "$HERE/fixtures/knowledge" "$WORK/check/knowledge"
cp "$NEW" "$WORK/debs/new.deb"; cp "$OLD" "$WORK/debs/old.deb"
chmod -R a+rX "$WORK"

# One image per release: the pinned base, the deb's dependencies, sudo and the two accounts.
cat > "$WORK/image/Dockerfile" <<DOCKERFILE
FROM ${BASES[$RELEASE]}
RUN apt-get update \\
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends sudo \\
 && DEBIAN_FRONTEND=noninteractive apt-get satisfy -y --no-install-recommends "$DEPENDS" \\
 && { DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $RECOMMENDS || true; } \\
 && useradd -m -s /bin/bash alice && useradd -m -s /bin/bash bob \\
 && echo 'alice ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/alice && chmod 0440 /etc/sudoers.d/alice
LABEL $LABEL=check
DOCKERFILE
IMAGE="$LABEL/check:$RELEASE-$(sha256sum "$WORK/image/Dockerfile" | cut -c1-12)"
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "==> Building the $RELEASE test image"
  docker build --quiet ${CFAB_DOCKER_NETWORK:+--network "$CFAB_DOCKER_NETWORK"} --label "$LABEL=check" -t "$IMAGE" "$WORK/image" >/dev/null || die "the test image could not be built"
fi

FAILED=0
for c in "${CASES[@]}"; do
  name="cfab-packaging-check-$c-$$"
  CONTAINERS+=("$name")
  net=()
  [[ "$c" == C2 ]] && net=(--network none)
  if docker run -d --name "$name" --label "$LABEL=check" --cpus 4 "${net[@]}" \
       -v "$WORK/debs:/debs:ro" -v "$WORK/check:/check:ro" "$IMAGE" sleep infinity >/dev/null 2>&1 \
     && docker exec "$name" bash /check/container-cases.sh "$c" /debs/new.deb /debs/old.deb "$NEW_V" "$OLD_V" \
          > "$WORK/$c.out" 2>&1; then
    echo "PASS $c ${TITLES[$c]} ($RELEASE)"
    [[ -n "${CONTAINER_CHECK_VERBOSE:-}" ]] && sed 's/^/    /' "$WORK/$c.out"
  else
    echo "FAIL $c ${TITLES[$c]} ($RELEASE)"
    sed 's/^/    /' "$WORK/$c.out" 2>/dev/null
    FAILED=1
  fi
  [[ -z "${CONTAINER_CHECK_VERBOSE:-}" ]] && grep -h "median context status" "$WORK/$c.out" 2>/dev/null | sed 's/^ */    /'
  docker rm -f "$name" >/dev/null 2>&1
done
exit "$FAILED"
