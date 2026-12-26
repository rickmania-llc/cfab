#!/usr/bin/env bash
# The checks a frozen folder must pass before a build accepts it. Runs inside the freeze container,
# where the venv's CLI is the reference the frozen one is compared with.
#
# Usage: verify-bundle.sh FROZEN_DIR VERSION FIXTURE_DIR COMMIT    (exit 0 = every check passed)

set -uo pipefail

FROZEN="$1"; VERSION="$2"; FIXTURE="$3"; COMMIT="$4"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV=/opt/venv
H="$(mktemp -d)"
trap 'rm -rf "$H"' EXIT
FAILED=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1: $2"; FAILED=1; }

bash "$HERE/../tests/cli-smoke.sh" "$FROZEN/cfab" "$VERSION" "$FIXTURE" || FAILED=1

# Help is compared against a store that exists: with none, a gated verb's --help is refused by both.
run_in() { env -i HOME="$H" USER=verify LOGNAME=verify PATH=/usr/bin:/bin LANG=C.UTF-8 COLUMNS=100 "$@"; }
run_in "$FROZEN/cfab" setup >/dev/null 2>&1 || fail "2 help parity" "setup for the comparison store failed"
mismatches=0; compared=0
while IFS= read -r path; do
  # shellcheck disable=SC2206
  words=($path)
  frozen_out="$(run_in "$FROZEN/cfab" "${words[@]}" --help 2>&1; echo "exit=$?")"
  venv_out="$(run_in "$VENV/bin/cfab" "${words[@]}" --help 2>&1; echo "exit=$?")"
  compared=$((compared + 1))
  if [[ "$frozen_out" != "$venv_out" || "$frozen_out" == *'"ok": false'* ]]; then
    mismatches=$((mismatches + 1))
    echo "  help differs or is refused: cfab ${path:-(root)}"
  fi
done < <(run_in "$VENV/bin/python" - <<'PY'
import click
from cfab_cli.cli import cli

def walk(cmd, path):
    yield path
    if isinstance(cmd, click.Group):
        ctx = click.Context(cmd, info_name="cfab")
        for name in cmd.list_commands(ctx):
            sub = cmd.get_command(ctx, name)
            if sub is not None:
                yield from walk(sub, path + [name])

for p in walk(cli, []):
    print(" ".join(p))
PY
)
[[ $compared -gt 1 && $mismatches -eq 0 ]] && pass "2 help parity ($compared commands)" \
  || fail "2 help parity" "$mismatches of $compared differ"

stray="$(find "$FROZEN" -name '*factory_bookkeeping*' -not -path "$FROZEN/_internal/cfab_cli/payload/*")"
listing="$("$VENV/bin/pyi-archive_viewer" --list --recursive --brief "$FROZEN/cfab" 2>&1)"; listed=$?
if [[ -n "$stray" ]]; then
  fail "3 no frozen bookkeeping" "found: $stray"
elif [[ $listed -ne 0 || -z "$listing" ]]; then
  fail "3 no frozen bookkeeping" "the module archive could not be listed: $(head -c 300 <<<"$listing")"
elif grep -q factory_bookkeeping <<<"$listing"; then
  fail "3 no frozen bookkeeping" "the module archive holds factory_bookkeeping"
else
  pass "3 no frozen bookkeeping"
fi

payload_report="$(run_in "$VENV/bin/python" - "$FROZEN/_internal/cfab_cli/payload" "$VERSION" "$COMMIT" <<'PY'
import json, os, re, sys
from pathlib import Path
import cfab_cli

frozen, version, commit = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
installed = Path(cfab_cli.__file__).resolve().parent / "payload"

def files(root, skip_caches):
    out = {}
    for dirpath, dirnames, names in os.walk(root):
        if skip_caches:
            dirnames[:] = [d for d in dirnames if d not in ("__pycache__", ".pytest_cache")]
        for name in names:
            if skip_caches and name.endswith(".pyc"):
                continue
            path = Path(dirpath) / name
            out[path.relative_to(root).as_posix()] = path
    return out

want, have = files(installed, True), files(frozen, False)
problems = [f"cache in the frozen payload: {r}" for r in have if "__pycache__" in r or r.endswith(".pyc")]
problems += [f"missing: {r}" for r in sorted(set(want) - set(have))]
problems += [f"extra: {r}" for r in sorted(set(have) - set(want))]
problems += [f"differs: {r}" for r in sorted(set(want) & set(have)) if want[r].read_bytes() != have[r].read_bytes()]
print("4", "; ".join(problems[:10]) if problems else "ok")
try:
    build = json.loads((frozen / "BUILD.json").read_text(encoding="utf-8"))
    good = (build.get("version") == version and build.get("dirty") is False and build.get("commit") == commit
            and re.fullmatch(r"[0-9a-f]{40}", commit))
    print("5", "ok" if good else f"unexpected BUILD.json: {build}")
except (OSError, ValueError) as exc:
    print("5", f"unreadable BUILD.json: {exc}")
PY
)"
for n in 4 5; do
  line="$(grep "^$n " <<<"$payload_report")"
  label=$([[ $n == 4 ]] && echo "4 payload matches the installed package" || echo "5 BUILD.json")
  [[ "$line" == "$n ok" ]] && pass "$label" || fail "$label" "${line#"$n "}"
done

exit "$FAILED"
