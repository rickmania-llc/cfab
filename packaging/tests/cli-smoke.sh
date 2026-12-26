#!/usr/bin/env bash
# Smoke checks of a frozen cfab: its version, setup end to end, the packaged model, and an offline
# semantic search on the fixture knowledge. Needs no Python: it runs on clean containers and machines.
# Every run happens in a throwaway home with an empty environment.
#
# Usage: cli-smoke.sh CLI VERSION FIXTURE_DIR    (exit 0 = every check passed)
# CLI_SMOKE_PATH replaces the PATH the CLI runs with, to prove it needs no Python on it.

set -uo pipefail

CLI="$1"; VERSION="$2"; FIXTURE="$3"
SMOKE_PATH="${CLI_SMOKE_PATH:-/usr/sbin:/usr/bin:/sbin:/bin}"
H="$(mktemp -d)"; STUBS="$(mktemp -d)"
trap 'rm -rf "$H" "$STUBS"' EXIT

FAILED=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1: $2"; FAILED=1; }
run() { env -i HOME="$H" USER=smoke LOGNAME=smoke PATH="$SMOKE_PATH" LANG=C.UTF-8 XDG_DATA_HOME="$H/xdg-data" "$CLI" "$@" 2>/dev/null; }
has() { [[ "$2" == *"$1"* ]]; }

out="$(run --version)"
[[ "$out" == "cfab, version $VERSION" ]] && pass "1 version" || fail "1 version" "got '$out'"

out="$(run setup --check)"
has '"state": "never_set_up"' "$out" && pass "6 check before setup" || fail "6 check before setup" "not never_set_up"
out="$(run setup)"
has '"ok": true' "$out" && pass "6 setup" || fail "6 setup" "$(head -c 400 <<<"$out")"
out="$(run setup)"
has '"written": 0' "$out" && has '"files_touched": []' "$out" && pass "6 second setup writes nothing" \
  || fail "6 second setup writes nothing" "$(head -c 400 <<<"$out")"
out="$(run setup --check)"
has '"state": "current"' "$out" && pass "6 check after setup" || fail "6 check after setup" "not current"
# Without a Python 3.10 on the machine the session helper has nothing to run on, and setup says so.
if [[ -f "$H/xdg-data/cfab/sessions/run.py" ]]; then
  pass "6 session helper placed"
else
  out="$(run setup)"
  has '"sessions": "skipped"' "$out" && has 'Python 3.10' "$out" && pass "6 session helper skipped with its reason" \
    || fail "6 session helper" "neither placed nor explained: $(head -c 400 <<<"$out")"
fi
out="$(run sessions --json)"
has '"ok": true' "$out" && has '"data": []' "$out" && pass "6 sessions are listed" || fail "6 sessions are listed" "$(head -c 400 <<<"$out")"
[[ ! -e "$H/.bashrc" && ! -e "$H/.zshrc" ]] && pass "6 no start-up file was made" || fail "6 no start-up file was made" "there is one"
out="$(run create-epic smoke-epic "Smoke epic")"
has '"ok": true' "$out" && pass "6 gated write verb" || fail "6 gated write verb" "$(head -c 400 <<<"$out")"
out="$(run run cancel 00000000-0000-4000-8000-000000000000)"
has '"factory_bookkeeping_result"' "$out" && pass "6 run cancel reaches bookkeeping" \
  || fail "6 run cancel reaches bookkeeping" "$(head -c 400 <<<"$out")"
printf '#!/bin/sh\necho "codex 1.0.0"\n' > "$STUBS/codex"; chmod +x "$STUBS/codex"
out="$(env -i HOME="$H" USER=smoke LOGNAME=smoke PATH="$STUBS:$SMOKE_PATH" LANG=C.UTF-8 XDG_DATA_HOME="$H/xdg-data" "$CLI" setup 2>/dev/null)"
has '"codex": "deployed"' "$out" && pass "6 Codex adapter deployed" || fail "6 Codex adapter deployed" "$(head -c 600 <<<"$out")"

mkdir -p "$H/xdg-data"
out="$(run model status --verify)"
has '"source": "package"' "$out" && has '"verified": true' "$out" && pass "7 packaged model verified" \
  || fail "7 packaged model verified" "$(head -c 400 <<<"$out")"

mkdir -p "$H/.cfab/knowledge"
cp -R "$FIXTURE/." "$H/.cfab/knowledge/"
out="$(run rebuild)"
has '"ok": true' "$out" && pass "8 rebuild" || fail "8 rebuild" "$(head -c 400 <<<"$out")"
out="$(run search "how often are the plants given water" --mode semantic)"
if has '"mode": "semantic"' "$out" && ! has '"result_count": 0' "$out" && ! has '"degraded": true' "$out"; then
  pass "8 semantic search"
else
  fail "8 semantic search" "$(head -c 600 <<<"$out")"
fi

exit "$FAILED"
