#!/usr/bin/env bash
# Set the product series (MAJOR.MINOR) in the repository's VERSION file.
# Creates no tag and makes no commit: the build number comes from tags at build time.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/version.sh
. "$HERE/lib/version.sh"
VERSION_FILE="$HERE/../VERSION"

if [[ $# -ne 1 ]]; then
  echo "usage: packaging/set-version.sh MAJOR.MINOR" >&2
  exit 2
fi
if ! version_series_valid "$1"; then
  echo "error: '$1' is not MAJOR.MINOR (decimal integers without leading zeros); VERSION is unchanged" >&2
  exit 2
fi

old="(none)"
[[ -f "$VERSION_FILE" ]] && old="$(cat "$VERSION_FILE")"
printf '%s\n' "$1" > "$VERSION_FILE.tmp"
mv "$VERSION_FILE.tmp" "$VERSION_FILE"
echo "VERSION: $old -> $1"
echo "Commit VERSION for a build to use it."
