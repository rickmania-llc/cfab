#!/usr/bin/env bash
# Inspects a built CFAB deb without installing it. A check whose reference is missing fails.
#
# Usage: deb-check.sh DEB --version X.Y.N --templates DIR --setup-block FILE --asar-module DIR
#   --templates     electron-builder's templates/linux folder of the build's node_modules
#   --setup-block   packaging/deb/after-install-setup.sh of the build's snapshot
#   --asar-module   the build's node_modules/@electron/asar, to read the packaged app's package.json
# Exit 0 = every check passed.

set -uo pipefail

DEB=""; VERSION=""; TEMPLATES=""; SETUP_BLOCK=""; ASAR_MODULE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) VERSION="${2:-}"; shift 2 ;;
    --templates) TEMPLATES="${2:-}"; shift 2 ;;
    --setup-block) SETUP_BLOCK="${2:-}"; shift 2 ;;
    --asar-module) ASAR_MODULE="${2:-}"; shift 2 ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) DEB="$1"; shift ;;
  esac
done

FAILED=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1: $2"; FAILED=1; }
[[ -f "$DEB" ]] || { echo "FAIL the deb '$DEB' does not exist"; exit 1; }

INSTALL_ROOT="/opt/CFAB Desktop"
EXECUTABLE=cfab-desktop
PRODUCT="CFAB Desktop"
CLI_DIR="$INSTALL_ROOT/resources/cfab-cli"
MODEL_DIR="$CLI_DIR/_internal/cfab_cli/models/all-MiniLM-L6-v2"
DEPENDS=(libgtk-3-0 libnotify4 libnss3 libxss1 libxtst6 xdg-utils libatspi2.0-0 libuuid1 libsecret-1-0 libgbm1 'libasound2t64|libasound2' libglib2.0-bin python3)
MAX_GLIBC=2.35
MAX_GLIBCXX=3.4.30

X="$(mktemp -d)"; C="$(mktemp -d)"
trap 'rm -rf "$X" "$C"' EXIT
dpkg-deb -x "$DEB" "$X" && dpkg-deb -e "$DEB" "$C" || { echo "FAIL the deb could not be unpacked"; exit 1; }
field() { dpkg-deb -f "$DEB" "$1" 2>/dev/null; }

problems=()
[[ "$(field Package)" == cfab-desktop ]] || problems+=("Package is '$(field Package)'")
if [[ -z "$VERSION" ]]; then problems+=("no --version to compare with"); elif [[ "$(field Version)" != "$VERSION" ]]; then
  problems+=("Version is '$(field Version)', expected '$VERSION'"); fi
depends=" $(field Depends | tr -d ' ' | tr ',' ' ') "
for name in "${DEPENDS[@]}"; do [[ "$depends" == *" $name "* ]] || problems+=("Depends lacks $name"); done
[[ "$(field Recommends)" == libappindicator3-1 ]] || problems+=("Recommends is '$(field Recommends)'")
[[ ${#problems[@]} -eq 0 ]] && pass "1 control fields" || fail "1 control fields" "${problems[*]}"

problems=()
link="$X/usr/bin/cfab"
if [[ ! -L "$link" ]]; then problems+=("/usr/bin/cfab is not a link")
elif [[ "$(readlink "$link")" != "$CLI_DIR/cfab" ]]; then problems+=("/usr/bin/cfab points at '$(readlink "$link")'"); fi
[[ -f "$X$CLI_DIR/cfab" && -x "$X$CLI_DIR/cfab" ]] || problems+=("the frozen executable is missing or not executable")
for name in model.onnx tokenizer.json LICENSE NOTICE; do [[ -s "$X$MODEL_DIR/$name" ]] || problems+=("model folder lacks $name"); done
# A named package in each, so an empty or cut-off list fails.
grep -q '^numpy [0-9]' "$X$CLI_DIR/THIRD-PARTY-LICENSES.txt" 2>/dev/null || problems+=("the licence texts of the Python packages are missing")
grep -q '^react [0-9]' "$X$INSTALL_ROOT/resources/THIRD-PARTY-LICENSES.txt" 2>/dev/null || problems+=("the licence texts of the npm packages are missing")
grep -qx 'Copyright: 2026 Rickmania LLC' "$X/usr/share/doc/cfab-desktop/copyright" 2>/dev/null || problems+=("the copyright file is missing")
[[ -f "$X$INSTALL_ROOT/resources/build-info.json" ]] || problems+=("resources/build-info.json is missing")
[[ ${#problems[@]} -eq 0 ]] && pass "2 contents" || fail "2 contents" "${problems[*]}"

json_version() { node -e 'try { const v = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).version; console.log(typeof v === "string" ? v : "") } catch { console.log("") }' "$1"; }
info_v="$(json_version "$X$INSTALL_ROOT/resources/build-info.json")"
payload_v="$(json_version "$X$CLI_DIR/_internal/cfab_cli/payload/BUILD.json")"
app_v=""
if [[ -n "$ASAR_MODULE" && -d "$ASAR_MODULE" ]]; then
  app_v="$(node -e 'const asar = require(process.argv[1]); console.log(JSON.parse(asar.extractFile(process.argv[2], "package.json").toString()).version)' \
    "$ASAR_MODULE" "$X$INSTALL_ROOT/resources/app.asar" 2>/dev/null)"
fi
if [[ -n "$VERSION" && "$(field Version)" == "$VERSION" && "$info_v" == "$VERSION" && "$payload_v" == "$VERSION" && "$app_v" == "$VERSION" ]]; then
  pass "3 one version ($VERSION)"
else
  fail "3 one version" "deb '$(field Version)', build-info.json '$info_v', BUILD.json '$payload_v', app package.json '$app_v', expected '$VERSION'"
fi

# The package promises 22.04, so one newer symbol version in any binary breaks it there.
newer() { [[ "$1" != "$2" && "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -1)" == "$1" ]]; }
problems=(); elves=0
while IFS= read -r -d '' file; do
  magic=""; IFS= read -r -n 4 -d '' magic < "$file" 2>/dev/null
  [[ "$magic" == $'\x7fELF' ]] || continue
  elves=$((elves + 1))
  while read -r lib ver; do
    if [[ "$lib" == GLIBC ]] && newer "$ver" "$MAX_GLIBC"; then problems+=("${file#"$X"} needs GLIBC_$ver"); fi
    if [[ "$lib" == GLIBCXX ]] && newer "$ver" "$MAX_GLIBCXX"; then problems+=("${file#"$X"} needs GLIBCXX_$ver"); fi
  done < <(objdump -T "$file" 2>/dev/null | grep -oE '\b(GLIBC|GLIBCXX)_[0-9][0-9.]*' | sort -u | tr '_' ' ')
done < <(find "$X" -type f -size +0 -print0)
if [[ $elves -eq 0 ]]; then fail "4 library versions" "no ELF file found"
elif [[ ${#problems[@]} -eq 0 ]]; then pass "4 library versions ($elves ELF files)"
else fail "4 library versions" "$(printf '%s; ' "${problems[@]:0:20}")"; fi

expand() {
  sed -e "s|\${executable}|$EXECUTABLE|g" -e "s|\${sanitizedProductName}|$PRODUCT|g" -e "s|\${productFilename}|$PRODUCT|g" "$1"
}
problems=()
if [[ ! -f "$TEMPLATES/after-install.tpl" || ! -f "$TEMPLATES/after-remove.tpl" ]]; then
  problems+=("the default templates are missing from '$TEMPLATES'")
elif [[ ! -f "$SETUP_BLOCK" ]]; then
  problems+=("the setup block '$SETUP_BLOCK' is missing")
else
  postinst="$(cat "$C/postinst" 2>/dev/null)"
  head_part="$(expand "$TEMPLATES/after-install.tpl")"
  tail_part="$(cat "$SETUP_BLOCK")"
  [[ "$postinst" == "$head_part"* ]] || problems+=("the install script does not begin with the default template")
  [[ "$postinst" == *"$tail_part" ]] || problems+=("the install script does not end with the setup block")
  [[ "$(cat "$C/postrm" 2>/dev/null)" == "$(expand "$TEMPLATES/after-remove.tpl")" ]] || problems+=("the removal script is not the default template")
fi
[[ ${#problems[@]} -eq 0 ]] && pass "5 install and removal scripts" || fail "5 install and removal scripts" "${problems[*]}"

if dpkg --compare-versions "$(field Version)" gt 0.1.1399; then pass "6 newer than 0.1.1399"; else fail "6 newer than 0.1.1399" "$(field Version)"; fi

exit "$FAILED"
