#!/usr/bin/env bash
# Build the CFAB deb with build-deb.sh and install it on this machine with sudo apt-get.
# The package's own install script sets up the account that runs this; nothing else is deployed.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: packaging/install-deb.sh [--ref REF] [--allow-downgrade]

  --ref REF          Commit, branch or tag to build (default: HEAD).
  --allow-downgrade  Install even when the installed version is newer.

Stops before building when the installed app is running or when the version would go down.
USAGE
}

die() { echo "error: $*" >&2; exit 1; }

PKG=cfab-desktop
INSTALL_ROOT="/opt/CFAB Desktop"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$HERE/.." && pwd)"
# shellcheck source=lib/version.sh
. "$HERE/lib/version.sh"

REF=HEAD
ALLOW_DOWNGRADE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --ref) [[ $# -ge 2 ]] || die "--ref needs a value"; REF="$2"; shift 2 ;;
    --allow-downgrade) ALLOW_DOWNGRADE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

for tool in git dpkg dpkg-query apt-get sudo; do
  command -v "$tool" >/dev/null 2>&1 || die "'$tool' is needed and is not on PATH"
done

# Matches /proc/<pid>/exe, so a renamed or rewritten command line still counts.
installed_app_running() {
  local exe
  for exe in /proc/[0-9]*/exe; do
    [[ "$(readlink "$exe" 2>/dev/null)" == "$INSTALL_ROOT/$PKG"* ]] && return 0
  done
  return 1
}
package_status() { dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null || true; }

if installed_app_running; then
  die "the installed CFAB Desktop is running; quit it first (its terminal sessions end when it quits)"
fi

COMMIT="$(git -C "$REPO_DIR" rev-parse --verify "$REF^{commit}" 2>/dev/null)" || die "unknown ref: $REF"
VERSION="$(version_resolve "$REPO_DIR" "$COMMIT")" || exit 1
APT_FLAGS=(-y)
if [[ "$(package_status "$PKG")" == installed ]]; then
  INSTALLED="$(dpkg-query -W -f='${Version}' "$PKG")"
  echo "==> $PKG $INSTALLED is installed; this build is $VERSION"
  if dpkg --compare-versions "$VERSION" lt "$INSTALLED"; then
    [[ $ALLOW_DOWNGRADE -eq 1 ]] || die "$VERSION is older than the installed $INSTALLED (pass --allow-downgrade to install it anyway)"
    APT_FLAGS+=(--allow-downgrades)
  elif dpkg --compare-versions "$VERSION" eq "$INSTALLED"; then
    APT_FLAGS+=(--reinstall)
  fi
fi

LOG="$(mktemp)"
STAGE="$(mktemp -d)"
trap 'rm -rf "$LOG" "$STAGE"' EXIT
"$HERE/build-deb.sh" --ref "$COMMIT" | tee "$LOG"
DEB="$(sed -n 's/^path: //p' "$LOG" | tail -1)"
[[ -n "$DEB" && -f "$DEB" ]] || die "the build reported no deb"

# apt reads a local deb as the _apt user, which cannot see into a home directory.
chmod 755 "$STAGE"
install -m 644 "$DEB" "$STAGE/"
echo "==> Installing $(basename "$DEB") (sudo)"
sudo apt-get install "${APT_FLAGS[@]}" "$STAGE/$(basename "$DEB")"
echo "==> Installed $PKG $(dpkg-query -W -f='${Version}' "$PKG")"
