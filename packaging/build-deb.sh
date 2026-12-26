#!/usr/bin/env bash
# Build the CFAB deb from a commit: the CLI frozen in an Ubuntu 22.04 container, the app, the package.
# Installs nothing and needs no root. Every input comes from a `git archive` snapshot of the commit.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: packaging/build-deb.sh [--ref REF] [--version X.Y.N] [--out DIR]

  --ref REF          Commit, branch or tag to build (default: HEAD). Uncommitted changes are not built.
  --version X.Y.N    Use this version as given and neither read nor create a tag (test builds).
  --out DIR          Where the finished deb is copied, relative to the current directory (default:
                     debs/ inside the build folder, which the clean-up between builds keeps).

Set CFAB_DOCKER_NETWORK=host when a VPN or firewall blocks Docker's own network.

The build folder is $CFAB_BUILD_DIR, default ${XDG_CACHE_HOME:-~/.cache}/cfab-build. One build at
a time may use it.
USAGE
}

die() { echo "error: $*" >&2; exit 1; }

# Only builtins run before the tool check, so a missing tool is reported before any work.
HERE="${BASH_SOURCE[0]%/*}"
[[ "$HERE" == "${BASH_SOURCE[0]}" ]] && HERE=.
HERE="$(cd "$HERE" && pwd)"
# shellcheck source=lib/version.sh
. "$HERE/lib/version.sh"

LABEL=cfab-packaging
MARKER=.cfab-build
LOCK=.cfab-build.lock
SNAPSHOT_PATHS=(VERSION packaging cfab/cfab-cli cfab/branch-lib cfab/deploy cfab-desktop)
UBUNTU_2404=ubuntu:24.04@sha256:2198e4c65076e9cb0b3d695219df667c0e3b0072da64ca3c2648aca17dcecaf5
CONTAINERS=()
TEMPS=()
cleanup() {
  if [[ ${#CONTAINERS[@]} -gt 0 ]]; then docker rm -f "${CONTAINERS[@]}" >/dev/null 2>&1 || true; fi
  if [[ ${#TEMPS[@]} -gt 0 ]]; then rm -rf "${TEMPS[@]}"; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# docker_run NAME ARGS...: a labelled container capped at four CPUs, removed on any exit of this script.
docker_run() {
  local name="cfab-packaging-$1-$$"; shift
  CONTAINERS+=("$name")
  docker run --rm --name "$name" --label "$LABEL=build" --cpus 4 "$@"
}

# prepare ARGS...: everything up to the snapshot, then the snapshot's own copy of this script runs the rest.
prepare() {
  local ref=HEAD version_override="" out_dir="" repo_dir build_dir commit version tag_due tool
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --ref) [[ $# -ge 2 ]] || die "--ref needs a value"; ref="$2"; shift 2 ;;
      --version) [[ $# -ge 2 ]] || die "--version needs a value"; version_override="$2"; shift 2 ;;
      --out) [[ $# -ge 2 ]] || die "--out needs a value"; out_dir="$2"; shift 2 ;;
      -h|--help) usage; exit 0 ;;
      *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
  done
  if [[ -n "$version_override" ]]; then
    version_check "$version_override" || exit 2
  fi
  # The rest of the build works from inside the build folder, so a relative --out is the caller's.
  [[ -n "$out_dir" && "$out_dir" != /* ]] && out_dir="$PWD/$out_dir"

  local missing=()
  for tool in git docker node npm dpkg-deb objdump sha256sum; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
  done
  if [[ ${#missing[@]} -gt 0 ]]; then
    for tool in "${missing[@]}"; do echo "error: '$tool' is needed for a build and is not on PATH" >&2; done
    exit 1
  fi
  docker info >/dev/null 2>&1 || die "the Docker daemon is not reachable ('docker info' failed): start it, or check that this account may use it"

  repo_dir="$(cd "$HERE/.." && pwd)"
  build_dir="${CFAB_BUILD_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/cfab-build}"
  commit="$(git -C "$repo_dir" rev-parse --verify "$ref^{commit}" 2>/dev/null)" || die "unknown ref: $ref"
  if [[ -n "$version_override" ]]; then
    version="$version_override"
    tag_due=0
  else
    version="$(version_resolve "$repo_dir" "$commit")" || exit 1
    tag_due=1
  fi
  echo "==> Building cfab-desktop $version from $ref ($(git -C "$repo_dir" rev-parse --short "$commit"))"
  if [[ "$commit" == "$(git -C "$repo_dir" rev-parse -q --verify HEAD)" \
        && -n "$(git -C "$repo_dir" status --porcelain -- "${SNAPSHOT_PATHS[@]}")" ]]; then
    echo "    note: the working tree has uncommitted changes; they are not built"
  fi

  # The marker stops the clean-up below from emptying a folder this script did not create.
  if [[ -d "$build_dir" && ! -e "$build_dir/$MARKER" && -n "$(ls -A "$build_dir")" ]]; then
    die "$build_dir exists and is not a build folder of this script; set CFAB_BUILD_DIR elsewhere"
  fi
  mkdir -p "$build_dir"
  build_dir="$(cd "$build_dir" && pwd)"
  # Two builds in one folder would delete each other's snapshot and node_modules mid-build.
  command -v flock >/dev/null 2>&1 || die "'flock' is needed for a build and is not on PATH"
  exec 9>"$build_dir/$LOCK"
  flock -n 9 || die "another build is using $build_dir; wait for it, or set CFAB_BUILD_DIR elsewhere"
  touch "$build_dir/$MARKER"
  # A rebuild reuses node_modules and the model, which take the longest to fetch.
  find "$build_dir" -mindepth 1 -maxdepth 1 ! -name "$MARKER" ! -name "$LOCK" ! -name model-cache ! -name debs ! -name cfab-desktop \
    -exec rm -rf -- {} +
  if [[ -d "$build_dir/cfab-desktop" ]]; then
    find "$build_dir/cfab-desktop" -mindepth 1 -maxdepth 1 ! -name node_modules ! -name .lock-hash -exec rm -rf -- {} +
  fi
  echo "==> Snapshot of $commit"
  git -C "$repo_dir" archive "$commit" "${SNAPSHOT_PATHS[@]}" | tar -x -C "$build_dir"
  grep -q CFAB_BUILD_FROM "$build_dir/packaging/build-deb.sh" 2>/dev/null \
    || die "$commit has no build script this one can hand the build to; build it with its own packaging/build-deb.sh"

  # The lock on descriptor 9 stays held across the exec.
  export CFAB_BUILD_FROM="$repo_dir" CFAB_BUILD_COMMIT="$commit" CFAB_BUILD_VERSION="$version" \
    CFAB_BUILD_TAG_DUE="$tag_due" CFAB_BUILD_OUT="$out_dir"
  exec "$BASH" "$build_dir/packaging/build-deb.sh"
}

[[ -n "${CFAB_BUILD_FROM:-}" ]] || prepare "$@"
REPO_DIR="$CFAB_BUILD_FROM"
COMMIT="$CFAB_BUILD_COMMIT"
VERSION="$CFAB_BUILD_VERSION"
TAG_DUE="$CFAB_BUILD_TAG_DUE"
OUT_DIR="$CFAB_BUILD_OUT"
unset CFAB_BUILD_FROM CFAB_BUILD_COMMIT CFAB_BUILD_VERSION CFAB_BUILD_TAG_DUE CFAB_BUILD_OUT
BUILD_DIR="$(cd "$HERE/.." && pwd)"

BUILT_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
BUILD_JSON="$(printf '{"version": "%s", "commit": "%s", "dirty": false, "built_at": "%s"}' "$VERSION" "$COMMIT" "$BUILT_AT")"
printf '%s\n' "$BUILD_JSON" > "$BUILD_DIR/cfab/cfab-cli/cfab_cli/payload/BUILD.json"
mkdir -p "$BUILD_DIR/cfab-desktop/build"
printf '%s\n' "$BUILD_JSON" > "$BUILD_DIR/cfab-desktop/build/build-info.json"

FREEZE_DIR="$BUILD_DIR/packaging/freeze"
IMAGE="cfab-packaging/freeze:$(cat "$FREEZE_DIR/Dockerfile" "$FREEZE_DIR/constraints.txt" | sha256sum | cut -c1-16)"
echo "==> Freeze image $IMAGE"
docker build --quiet ${CFAB_DOCKER_NETWORK:+--network "$CFAB_DOCKER_NETWORK"} --label "$LABEL=freeze" -t "$IMAGE" "$FREEZE_DIR" >/dev/null

FROZEN="$BUILD_DIR/cfab-desktop/build/cfab-cli"
rm -rf "$FROZEN"
mkdir -p "$FROZEN" "$BUILD_DIR/model-cache"
echo "==> Freezing and checking the CLI (Ubuntu 22.04)"
docker_run freeze ${CFAB_DOCKER_NETWORK:+--network "$CFAB_DOCKER_NETWORK"} --user "$(id -u):$(id -g)" \
  -v "$BUILD_DIR:/src:ro" -v "$FROZEN:/out" -v "$BUILD_DIR/model-cache:/model-cache" \
  --entrypoint bash "$IMAGE" /src/packaging/freeze/freeze.sh "$VERSION" "$COMMIT"

echo "==> Smoke checks of the frozen CLI (Ubuntu 24.04, no network)"
SMOKE="$(mktemp -d)"; TEMPS+=("$SMOKE")
cp "$BUILD_DIR/packaging/tests/cli-smoke.sh" "$SMOKE/"
cp -R "$BUILD_DIR/packaging/tests/fixtures/knowledge" "$SMOKE/knowledge"
chmod -R a+rX "$SMOKE"
docker_run smoke --network none --user "$(id -u):$(id -g)" \
  -v "$FROZEN:/opt/cfab-cli:ro" -v "$SMOKE:/smoke:ro" \
  "$UBUNTU_2404" bash /smoke/cli-smoke.sh /opt/cfab-cli/cfab "$VERSION" /smoke/knowledge

echo "==> Frozen CLI checked in $FROZEN"

APP_DIR="$BUILD_DIR/cfab-desktop"
cd "$APP_DIR"
# node-gyp and make start one job per core unless told otherwise.
export JOBS=4 npm_config_jobs=4 MAKEFLAGS=-j4
LOCK_HASH="$(sha256sum package-lock.json | cut -d' ' -f1)"
if [[ ! -d node_modules || "$(cat .lock-hash 2>/dev/null)" != "$LOCK_HASH" ]]; then
  echo "==> Installing dependencies (npm ci)"
  rm -f .lock-hash
  npm ci --no-audit --no-fund
  echo "$LOCK_HASH" > .lock-hash
else
  echo "==> Dependencies unchanged, reusing node_modules"
fi
echo "==> Bundling (electron-vite build)"
./node_modules/.bin/electron-vite build

TEMPLATES="$APP_DIR/node_modules/app-builder-lib/templates/linux"
SETUP_BLOCK="$BUILD_DIR/packaging/deb/after-install-setup.sh"
cat "$TEMPLATES/after-install.tpl" "$SETUP_BLOCK" > build/after-install.sh
ln -sfn "/opt/CFAB Desktop/resources/cfab-cli/cfab" build/cfab-link

node "$BUILD_DIR/packaging/lib/npm-licences.cjs" "$APP_DIR" build/third-party-licences.txt

echo "==> Packaging (electron-builder --linux deb)"
rm -rf dist
./node_modules/.bin/electron-builder --linux deb --publish never \
  --config electron-builder.deb.yml -c.extraMetadata.version="$VERSION"
DEB="$APP_DIR/dist/cfab-desktop_${VERSION}_amd64.deb"
[[ -f "$DEB" ]] || die "electron-builder produced no $(basename "$DEB") in $APP_DIR/dist"

echo "==> Checking the deb"
bash "$BUILD_DIR/packaging/tests/deb-check.sh" "$DEB" --version "$VERSION" --templates "$TEMPLATES" \
  --setup-block "$SETUP_BLOCK" --asar-module "$APP_DIR/node_modules/@electron/asar" || die "the deb failed its checks"

OUT_DIR="${OUT_DIR:-$BUILD_DIR/debs}"
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"
FINAL="$OUT_DIR/$(basename "$DEB")"
# Tagging first: a build that loses the version to another commit must not overwrite or delete that build's deb.
if [[ $TAG_DUE -eq 1 ]]; then
  version_tag "$REPO_DIR" "$COMMIT" "$VERSION" || die "the deb was not reported: tag v$VERSION could not be created"
fi
cp "$DEB" "$FINAL"
echo "path: $FINAL"
echo "version: $VERSION"
echo "sha256: $(sha256sum "$FINAL" | cut -d' ' -f1)"
