#!/usr/bin/env bash
# Harness for the refusals of packaging/build-deb.sh and packaging/install-deb.sh.
#
# build-deb.sh runs with only stub tools on PATH and its build folder under the case's temp folder.
# install-deb.sh runs as a copy inside a throwaway repository whose build-deb.sh is a stand-in, with
# stubs for sudo, apt-get, dpkg, dpkg-query, docker and cfab first on PATH, so no case can reach
# the real package manager. It refuses to run as root.
#
# Usage: bash packaging/tests/install-deb.test.sh    (exit 0 = all passed)

set -uo pipefail

TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
PKG_DIR="$(cd "$TEST_DIR/.." && pwd)"
BASH_BIN="$(command -v bash)"

if [[ "$(id -u)" -eq 0 ]]; then
  echo "refusing to run as root" >&2
  exit 1
fi

PASS=0; FAIL=0
CURRENT=""
SANDBOXES=()
cleanup() { [[ ${#SANDBOXES[@]} -gt 0 ]] && rm -rf "${SANDBOXES[@]}"; }
trap cleanup EXIT INT TERM

pass()   { PASS=$((PASS + 1)); echo "  [ok]   $1"; }
fail()   { FAIL=$((FAIL + 1)); echo "  [FAIL] $CURRENT: $1" >&2; }
case_hdr() { CURRENT="$1"; echo; echo "--- $1"; }
assert_eq() { [[ "$1" == "$2" ]] && pass "$3 == '$1'" || fail "$3: expected '$1', got '$2'"; }
assert_ne0() { [[ "$1" -ne 0 ]] && pass "$2 exits non-zero ($1)" || fail "$2: expected a non-zero exit"; }
assert_contains() { [[ "$2" == *"$1"* ]] && pass "$3 contains '$1'" || fail "$3: '$1' not in: $2"; }
assert_lacks() { [[ "$2" != *"$1"* ]] && pass "$3 lacks '$1'" || fail "$3: unexpected '$1' in: $2"; }

# build_case [TOOL...]: a temp folder T whose stub bin holds a recording stub for every tool named.
build_case() {
  T="$(mktemp -d)"; SANDBOXES+=("$T")
  mkdir -p "$T/bin"
  local tool
  for tool in "$@"; do
    printf '#!%s\necho "%s $*" >> "%s/calls.log"\n[[ "%s" == docker && "${1:-}" == info ]] && exit "${STUB_DOCKER_INFO_RC:-0}"\nexit 0\n' \
      "$BASH_BIN" "$tool" "$T" "$tool" > "$T/bin/$tool"
    chmod +x "$T/bin/$tool"
  done
  : > "$T/calls.log"
}
run_build_deb() {
  env -i HOME="$T/home" PATH="$T/bin" CFAB_BUILD_DIR="$T/build" "${EXTRA_ENV[@]}" \
    "$BASH_BIN" "$PKG_DIR/build-deb.sh" --version 0.2.9000 > "$T/out" 2>&1
  RC=$?
  OUT="$(cat "$T/out")"
}
EXTRA_ENV=()

case_hdr "[R5-T11] build-deb.sh with docker missing stops before any work and names it"
build_case git node npm dpkg-deb objdump sha256sum
run_build_deb
assert_ne0 "$RC" "build-deb.sh"
assert_contains "docker" "$OUT" "output"
[[ ! -e "$T/build" ]] && pass "build folder not created" || fail "the build folder was created"
assert_lacks "git archive" "$(cat "$T/calls.log")" "git stub calls"
assert_lacks "path:" "$OUT" "output"

case_hdr "[R5-T12] build-deb.sh with the Docker daemon unreachable stops before any work and names it"
build_case git docker node npm dpkg-deb objdump sha256sum
EXTRA_ENV=(STUB_DOCKER_INFO_RC=1)
run_build_deb
EXTRA_ENV=()
assert_ne0 "$RC" "build-deb.sh"
assert_contains "Docker daemon is not reachable" "$OUT" "output"
calls="$(grep '^docker ' "$T/calls.log")"
assert_lacks "docker build" "$calls" "docker stub calls"
assert_lacks "docker run" "$calls" "docker stub calls"
[[ ! -e "$T/build" ]] && pass "build folder not created" || fail "the build folder was created"

case_hdr "[R5-T13] build-deb.sh names every missing tool in one run"
build_case git node npm dpkg-deb sha256sum
run_build_deb
assert_ne0 "$RC" "build-deb.sh"
assert_contains "docker" "$OUT" "output"
assert_contains "objdump" "$OUT" "output"
[[ ! -e "$T/build" ]] && pass "build folder not created" || fail "the build folder was created"

case_hdr "[R5-T14] a build stops at once, removing nothing, while another build holds the build folder"
build_case git docker node npm dpkg-deb objdump sha256sum
for tool in mkdir touch find rm ls flock; do ln -s "$(command -v "$tool")" "$T/bin/$tool"; done
mkdir -p "$T/build/debs"
touch "$T/build/.cfab-build" "$T/build/debs/kept.deb" "$T/build/stale"
exec 8>"$T/build/.cfab-build.lock"
flock -n 8
run_build_deb
exec 8>&-
assert_ne0 "$RC" "build-deb.sh"
assert_contains "another build is using" "$OUT" "output"
[[ -e "$T/build/stale" && -e "$T/build/debs/kept.deb" ]] && pass "the build folder is untouched" || fail "the build folder was cleaned"
assert_lacks "git archive" "$(cat "$T/calls.log")" "git stub calls"

GIT_ID=(-c user.name=harness -c user.email=harness@example.invalid -c commit.gpgsign=false -c tag.gpgsign=false)
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1

case_hdr "[R5-T16] after the snapshot, the commit's own build script runs the rest with the commit, version and caller's --out"
T="$(mktemp -d)"; SANDBOXES+=("$T")
repo="$T/repo"
mkdir -p "$repo/cfab/cfab-cli" "$repo/cfab/branch-lib" "$repo/cfab/deploy" "$repo/cfab-desktop" "$T/bin" "$T/caller"
cp "$PKG_DIR/build-deb.sh" "$T/build-deb.sh"
mkdir -p "$repo/packaging/lib" && cp "$PKG_DIR/lib/version.sh" "$repo/packaging/lib/"
sed 's#^BUILD_DIR="$(cd "$HERE/.." && pwd)"$#&\necho "snapshot recipe: $COMMIT $VERSION $TAG_DUE $OUT_DIR $REPO_DIR"; exit 0#' \
  "$PKG_DIR/build-deb.sh" > "$repo/packaging/build-deb.sh"
printf '0.2\n' > "$repo/VERSION"
touch "$repo/cfab/cfab-cli/x" "$repo/cfab/branch-lib/x" "$repo/cfab/deploy/x" "$repo/cfab-desktop/x"
git -C "$repo" init -q -b main && git -C "$repo" add -A && git -C "$repo" "${GIT_ID[@]}" commit -q -m snapshot
cp "$T/build-deb.sh" "$repo/packaging/build-deb.sh"
for tool in docker node npm dpkg-deb objdump; do printf '#!%s\nexit 0\n' "$BASH_BIN" > "$T/bin/$tool"; chmod +x "$T/bin/$tool"; done
OUT="$(cd "$T/caller" && PATH="$T/bin:$PATH" CFAB_BUILD_DIR="$T/build" "$BASH_BIN" "$repo/packaging/build-deb.sh" --version 0.2.9000 --out rel 2>&1)"; RC=$?
assert_eq "0" "$RC" "build-deb.sh exit"
assert_contains "snapshot recipe: $(git -C "$repo" rev-parse HEAD) 0.2.9000 0 $T/caller/rel $repo" "$OUT" "output"
assert_contains "uncommitted changes" "$OUT" "output"

# install_case: a throwaway repository T/repo with a copy of install-deb.sh whose install root is T/root,
# a build-deb.sh stand-in, and recording stubs for sudo, apt-get, dpkg, dpkg-query, docker and cfab.
install_case() {
  T="$(mktemp -d)"; SANDBOXES+=("$T")
  local repo="$T/repo" stubs="$T/stubs"
  mkdir -p "$repo/packaging/lib" "$repo/cfab/deploy" "$stubs" "$T/root" "$T/debs"
  sed "s#^INSTALL_ROOT=.*#INSTALL_ROOT=\"$T/root\"#" "$PKG_DIR/install-deb.sh" > "$repo/packaging/install-deb.sh"
  cp "$PKG_DIR/lib/version.sh" "$repo/packaging/lib/"
  cat > "$repo/packaging/build-deb.sh" <<STUB
#!$BASH_BIN
echo "build-deb.sh \$*" >> "$T/build.calls"
[[ "\${STUB_BUILD_RC:-0}" -eq 0 ]] || exit "\$STUB_BUILD_RC"
echo deb > "$T/debs/cfab-desktop_0.2.3_amd64.deb"
echo "path: $T/debs/cfab-desktop_0.2.3_amd64.deb"
echo "version: 0.2.3"
echo "sha256: $(printf '%064d' 0)"
STUB
  printf '#!%s\necho "deploy $*" >> "%s/deploy.calls"\n' "$BASH_BIN" "$T" > "$repo/cfab/deploy/deploy-cfab-agents.sh"
  chmod +x "$repo/packaging/"*.sh "$repo/cfab/deploy/deploy-cfab-agents.sh"
  git -C "$repo" init -q -b main
  printf '0.2\n' > "$repo/VERSION"
  git -C "$repo" add -A && git -C "$repo" "${GIT_ID[@]}" commit -q -m older && git -C "$repo" tag v0.2.2
  git -C "$repo" "${GIT_ID[@]}" commit -q --allow-empty -m newer

  cat > "$stubs/sudo" <<STUB
#!$BASH_BIN
echo "sudo \$*" >> "$T/sudo.calls"
exec "\$@"
STUB
  cat > "$stubs/apt-get" <<STUB
#!$BASH_BIN
echo "apt-get \$*" >> "$T/apt.calls"
[[ "\${1:-}" == install ]] && exit "\${STUB_APT_RC:-0}"
exit 0
STUB
  cat > "$stubs/dpkg" <<STUB
#!$BASH_BIN
echo "dpkg \$*" >> "$T/dpkg.calls"
[[ "\${1:-}" == --compare-versions ]] && exec /usr/bin/dpkg "\$@"
exit 0
STUB
  cat > "$stubs/dpkg-query" <<STUB
#!$BASH_BIN
echo "dpkg-query \$*" >> "$T/dpkg-query.calls"
pkg="\${!#}"
case "\$pkg" in
  cfab-desktop) status="\${STUB_DESKTOP_STATUS-installed}"; version="\${STUB_DESKTOP_VERSION:-0.1.1399}" ;;
  *) exit 1 ;;
esac
[[ -n "\$status" ]] || { echo "dpkg-query: no packages found matching \$pkg" >&2; exit 1; }
case "\$*" in
  *Status-Status*) printf '%s' "\$status" ;;
  *Version*) printf '%s' "\$version" ;;
esac
STUB
  local tool
  for tool in docker cfab; do
    printf '#!%s\necho "%s $*" >> "%s/%s.calls"\n' "$BASH_BIN" "$tool" "$T" "$tool" > "$stubs/$tool"
  done
  chmod +x "$stubs/"*
}
run_install() {
  ( cd "$T/repo" && env PATH="$T/stubs:$PATH" "${EXTRA_ENV[@]}" "$BASH_BIN" packaging/install-deb.sh "$@" ) > "$T/out" 2>&1
  RC=$?
  OUT="$(cat "$T/out")"
}
calls() { cat "$T/$1.calls" 2>/dev/null; }
count() { calls "$1" | grep -c . ; }

install_case
if [[ "$(PATH="$T/stubs:$PATH" command -v sudo)" != "$T/stubs/sudo" \
      || "$(PATH="$T/stubs:$PATH" command -v apt-get)" != "$T/stubs/apt-get" ]]; then
  echo "sudo or apt-get does not resolve to the stubs; stopping" >&2
  exit 1
fi

case_hdr "[R7-T1] with no blocker it builds and installs the built deb through sudo apt-get"
install_case; run_install
assert_eq "1" "$(count build)" "build stand-in calls"
assert_eq "1" "$(calls sudo | grep -c 'apt-get install')" "sudo apt-get install calls"
assert_contains "cfab-desktop_0.2.3_amd64.deb" "$(calls sudo)" "sudo arguments"
assert_eq "0" "$RC" "install-deb.sh exit"

case_hdr "[R7-T2] it stops when the installed app is running"
install_case
cp "$(command -v sleep)" "$T/root/cfab-desktop"
"$T/root/cfab-desktop" 60 & APP_PID=$!
run_install
kill "$APP_PID" 2>/dev/null; wait "$APP_PID" 2>/dev/null
assert_ne0 "$RC" "install-deb.sh"
assert_contains "installed CFAB Desktop is running" "$OUT" "message"
assert_eq "0" "$(count build)" "build stand-in calls"
assert_eq "0" "$(( $(count sudo) + $(count apt) ))" "sudo and apt-get calls"

case_hdr "[R7-T18] a running bundled cfab CLI is not taken for the running app"
install_case
mkdir -p "$T/root/resources/cfab-cli"
cp "$(command -v sleep)" "$T/root/resources/cfab-cli/cfab"
"$T/root/resources/cfab-cli/cfab" 60 & CLI_PID=$!
run_install
kill "$CLI_PID" 2>/dev/null; wait "$CLI_PID" 2>/dev/null
assert_eq "0" "$RC" "install-deb.sh exit"
assert_eq "1" "$(count build)" "build stand-in calls"

case_hdr "[R7-T6] it stops on a lower version without --allow-downgrade"
install_case; EXTRA_ENV=(STUB_DESKTOP_VERSION=0.2.5); run_install; EXTRA_ENV=()
assert_ne0 "$RC" "install-deb.sh"
assert_contains "0.2.3" "$OUT" "message"
assert_contains "0.2.5" "$OUT" "message"
assert_eq "0" "$(count build)" "build stand-in calls"
assert_eq "0" "$(count apt)" "apt-get calls"

case_hdr "[R7-T7] with --allow-downgrade it builds and installs the lower version"
install_case; EXTRA_ENV=(STUB_DESKTOP_VERSION=0.2.5); run_install --allow-downgrade; EXTRA_ENV=()
assert_eq "1" "$(count build)" "build stand-in calls"
assert_eq "1" "$(calls apt | grep -c 'install.*cfab-desktop_0.2.3_amd64.deb')" "apt-get install of the 0.2.3 deb"
assert_contains "--allow-downgrades" "$(calls apt)" "apt-get install"
assert_eq "0" "$RC" "install-deb.sh exit"

case_hdr "[R7-T8] an equal version is reinstalled"
install_case; EXTRA_ENV=(STUB_DESKTOP_VERSION=0.2.3); run_install; EXTRA_ENV=()
assert_eq "1" "$(count build)" "build stand-in calls"
assert_eq "1" "$(calls apt | grep -c 'install.*cfab-desktop_0.2.3_amd64.deb')" "apt-get install of the 0.2.3 deb"
assert_contains "--reinstall" "$(calls apt)" "apt-get install"

case_hdr "[R7-T9] no cfab-desktop installed at all goes ahead"
install_case; EXTRA_ENV=(STUB_DESKTOP_STATUS=); run_install; EXTRA_ENV=()
assert_eq "1" "$(count build)" "build stand-in calls"
assert_eq "1" "$(calls apt | grep -c 'install.*cfab-desktop_0.2.3_amd64.deb')" "apt-get install of the built deb"

case_hdr "[R7-T10] a failed build installs nothing and fails"
install_case; EXTRA_ENV=(STUB_BUILD_RC=1); run_install; EXTRA_ENV=()
assert_ne0 "$RC" "install-deb.sh"
assert_eq "0" "$(count apt)" "apt-get calls"

case_hdr "[R7-T11] a failed apt install is not reported as success"
install_case; EXTRA_ENV=(STUB_APT_RC=100); run_install; EXTRA_ENV=()
assert_ne0 "$RC" "install-deb.sh"

case_hdr "[R7-T12] it does not run the checkout deploy or cfab setup afterwards"
install_case; run_install
assert_eq "0" "$RC" "install-deb.sh exit"
assert_eq "0" "$(count cfab)" "cfab stub calls"
assert_eq "0" "$(count deploy)" "deploy script calls"

REPO_ROOT="$(cd "$PKG_DIR/.." && pwd)"

case_hdr "[R7-T13] the old script is gone from the tracked files"
assert_eq "" "$(git -C "$REPO_ROOT" ls-files cfab-desktop/scripts/upgrade-local.sh)" "tracked old script"

case_hdr "[R7-T14] the upgrade:local entry is gone from package.json"
has_key="$(node -e 'const p = require(process.argv[1]); console.log(Object.prototype.hasOwnProperty.call(p.scripts || {}, "upgrade:local"))' "$REPO_ROOT/cfab-desktop/package.json")"
assert_eq "false" "$has_key" "scripts has upgrade:local"

case_hdr "[R7-T15] no tracked file other than the test itself names the old script or entry"
hits="$(git -C "$REPO_ROOT" grep -l -e 'upgrade-local' -e 'upgrade:local' -- . ':!packaging/tests/install-deb.test.sh')"
assert_eq "" "$hits" "files naming the old script"

case_hdr "[R7-T16] the desktop package version is the development placeholder"
versions="$(node -e 'const p = require(process.argv[1]); const l = require(process.argv[2]); console.log([p.version, l.version, l.packages[""].version].join(" "))' \
  "$REPO_ROOT/cfab-desktop/package.json" "$REPO_ROOT/cfab-desktop/package-lock.json")"
assert_eq "0.0.0-dev 0.0.0-dev 0.0.0-dev" "$versions" "package.json, package-lock.json and its root package"

case_hdr "[R7-T17] the build outputs under cfab-desktop/build/ are ignored, the tracked build files are not"
for f in cfab-desktop/build/cfab-cli/cfab cfab-desktop/build/build-info.json; do
  git -C "$REPO_ROOT" check-ignore -q "$f" && pass "ignored: $f" || fail "not ignored: $f"
done
git -C "$REPO_ROOT" check-ignore -q cfab-desktop/build/afterPack.js && fail "afterPack.js is ignored" || pass "afterPack.js is not ignored"

echo
echo "passed: $PASS  failed: $FAIL"
[[ $FAIL -eq 0 ]]
