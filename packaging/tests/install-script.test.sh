#!/usr/bin/env bash
# Harness for packaging/deb/after-install-setup.sh, the setup block of the deb's install script.
#
# Every case runs a copy of the block whose CLI and log paths point into the case's temp folder,
# with stub runuser, getent and timeout first on PATH, so no case can reach the real
# /usr/bin/cfab, the real log or another account. It refuses to run as root.
#
# Usage: bash packaging/tests/install-script.test.sh    (exit 0 = all passed)

set -uo pipefail

TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
BLOCK="$(cd "$TEST_DIR/.." && pwd)/deb/after-install-setup.sh"

if [[ "$(id -u)" -eq 0 ]]; then
  echo "refusing to run as root" >&2
  exit 1
fi
unset SUDO_USER SUDO_UID PKEXEC_UID

PASS=0; FAIL=0
CURRENT=""
SANDBOXES=()
cleanup() { [[ ${#SANDBOXES[@]} -gt 0 ]] && rm -rf "${SANDBOXES[@]}"; }
trap cleanup EXIT INT TERM

pass()   { PASS=$((PASS + 1)); echo "  [ok]   $1"; }
fail()   { FAIL=$((FAIL + 1)); echo "  [FAIL] $CURRENT: $1" >&2; }
case_hdr() { CURRENT="$1"; echo; echo "--- $1"; }
assert_eq() { [[ "$1" == "$2" ]] && pass "$3 == '$1'" || fail "$3: expected '$1', got '$2'"; }
assert_contains() { [[ "$2" == *"$1"* ]] && pass "$3 contains '$1'" || fail "$3: '$1' not in: $2"; }
assert_lacks() { [[ "$2" != *"$1"* ]] && pass "$3 lacks '$1'" || fail "$3: unexpected '$1' in: $2"; }

# new_case: a fresh temp folder T with the stubs, a copy of the block and a CLI stand-in that exits 0.
new_case() {
  T="$(mktemp -d)"; SANDBOXES+=("$T")
  mkdir -p "$T/home/alice" "$T/stubs" "$T/cli"
  CLI="$T/cli/cfab"; LOG="$T/setup.log"
  sed -e "s#/usr/bin/cfab#$CLI#g" -e "s#/var/log/cfab-desktop-setup.log#$LOG#g" "$BLOCK" > "$T/block.sh"
  cat > "$T/stubs/getent" <<STUB
#!/usr/bin/env bash
[[ "\$1" == passwd ]] || exit 2
case "\$2" in
  alice|1001) echo "alice:x:1001:1001::$T/home/alice:/bin/bash" ;;
  bob|1002)   echo "bob:x:1002:1002::$T/home/bob:/bin/bash" ;;
  root|0)     echo "root:x:0:0:root:/root:/bin/bash" ;;
  *) exit 2 ;;
esac
STUB
  cat > "$T/stubs/timeout" <<STUB
#!/usr/bin/env bash
printf '%s\n' "\$@" > "$T/timeout.args"
[[ -n "\${STUB_TIMEOUT_RC:-}" ]] && exit "\$STUB_TIMEOUT_RC"
shift
exec "\$@"
STUB
  cat > "$T/stubs/runuser" <<STUB
#!/usr/bin/env bash
echo call >> "$T/runuser.calls"
printf '%s\n' "\$@" > "$T/runuser.args"
readlink /proc/self/fd/0 > "$T/runuser.stdin"
pwd > "$T/runuser.cwd"
[[ -n "\${STUB_RUNUSER_EXEC:-}" ]] || exit 0
while [[ \$# -gt 0 && "\$1" != "--" ]]; do shift; done
shift
exec "\$@"
STUB
  chmod +x "$T/stubs/"*
  cli_standin 0 "" ""
}
# cli_standin RC STDERR STDOUT: the CLI the block runs, when the runuser stub executes it.
cli_standin() {
  printf '#!/usr/bin/env bash\n[[ -n "%s" ]] && echo "%s" >&2\n[[ -n "%s" ]] && echo '"'"'%s'"'"'\nexit %s\n' \
    "$2" "$2" "$3" "$3" "$1" > "$CLI"
  chmod +x "$CLI"
}
# run_block [VAR=value ...] -- ARGS...: runs the copy with only the given invoking variables set.
run_block() {
  local -a vars=()
  while [[ $# -gt 0 && "$1" != "--" ]]; do vars+=("$1"); shift; done
  shift
  env -u SUDO_USER -u SUDO_UID -u PKEXEC_UID "${vars[@]}" PATH="$T/stubs:$PATH" \
    bash "$T/block.sh" "$@" > "$T/out" 2> "$T/err"
  RC=$?
}
runuser_calls() { [[ -f "$T/runuser.calls" ]] && wc -l < "$T/runuser.calls" | tr -d ' ' || echo 0; }
log_lines() { [[ -f "$LOG" ]] && wc -l < "$LOG" | tr -d ' ' || echo 0; }
runuser_args() { cat "$T/runuser.args" 2>/dev/null; }
# The assignments env -i gets, one per line, in order.
env_assignments() {
  awk 'f==2 && /^[A-Za-z_][A-Za-z0-9_]*=/ {print; next} f==2 {exit} f==1 && $0=="env" {getline; if ($0=="-i") f=2; next} $0=="--" {f=1}' "$T/runuser.args"
}
ACCOUNT_PATH() { echo "$T/home/alice/.local/bin:$T/home/alice/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin"; }

case_hdr "[R4-T1] SUDO_USER naming a real account runs setup as that account"
new_case; run_block SUDO_USER=alice -- configure
assert_eq "1" "$(runuser_calls)" "runuser calls"
assert_eq "-u alice" "$(runuser_args | head -2 | tr '\n' ' ' | sed 's/ $//')" "runuser account"
assert_eq "$CLI setup" "$(runuser_args | tail -2 | tr '\n' ' ' | sed 's/ $//')" "command"
assert_eq "0" "$RC" "block exit"

case_hdr "[R4-T2] PKEXEC_UID naming a real account, with SUDO_USER unset, runs setup as that account with its home"
new_case; run_block PKEXEC_UID=1001 -- configure
assert_eq "1" "$(runuser_calls)" "runuser calls"
assert_eq "-u alice" "$(runuser_args | head -2 | tr '\n' ' ' | sed 's/ $//')" "runuser account"
assert_contains "HOME=$T/home/alice" "$(env_assignments)" "environment"

case_hdr "[R4-T3] SUDO_USER wins over PKEXEC_UID"
new_case; mkdir -p "$T/home/bob"; run_block SUDO_USER=alice PKEXEC_UID=1002 -- configure
assert_eq "-u alice" "$(runuser_args | head -2 | tr '\n' ' ' | sed 's/ $//')" "runuser account"
assert_lacks "bob" "$(runuser_args)" "runuser arguments"

case_hdr "[R4-T4] an upgrade's configure call still runs setup"
new_case; run_block SUDO_USER=alice -- configure 0.2.3
assert_eq "1" "$(runuser_calls)" "runuser calls"

case_hdr "[R4-T5] setup gets only the five variables, from an empty environment"
new_case; run_block SUDO_USER=alice -- configure
expected="HOME=$T/home/alice
USER=alice
LOGNAME=alice
LANG=C.UTF-8
PATH=$(ACCOUNT_PATH)"
assert_eq "$(sort <<<"$expected")" "$(env_assignments | sort)" "env -i assignments"

case_hdr "[R4-T6] the invoking shell's variables do not reach setup"
new_case; run_block SUDO_USER=alice CFAB_DIR=/leak PYTHONPATH=/leak HOME=/root -- configure
assert_lacks "/leak" "$(runuser_args)" "runuser command line"
assert_eq "HOME=$T/home/alice" "$(env_assignments | grep '^HOME=')" "HOME assignment"

case_hdr "[R4-T7] setup runs from / with input from /dev/null under a 300 second timeout"
new_case; run_block SUDO_USER=alice -- configure
assert_eq "300" "$(head -1 "$T/timeout.args" 2>/dev/null)" "timeout duration"
assert_eq "runuser" "$(sed -n 2p "$T/timeout.args" 2>/dev/null)" "timeout wraps"
assert_eq "/dev/null" "$(cat "$T/runuser.stdin" 2>/dev/null)" "stdin"
assert_eq "/" "$(cat "$T/runuser.cwd" 2>/dev/null)" "working directory"

case_hdr "[R4-T8] SUDO_USER=root identifies no account"
new_case; echo "earlier" > "$LOG"; run_block SUDO_USER=root -- configure
assert_eq "0" "$(runuser_calls)" "runuser calls"
assert_eq "2" "$(log_lines)" "log lines"
assert_eq "0" "$RC" "block exit"

case_hdr "[R4-T9] an account getent does not know identifies no account"
new_case; run_block SUDO_USER=nosuch -- configure
assert_eq "0" "$(runuser_calls)" "runuser calls"
assert_eq "1" "$(log_lines)" "log lines"
assert_eq "0" "$RC" "block exit"

case_hdr "[R4-T10] an account whose home does not exist identifies no account"
new_case; run_block SUDO_USER=bob -- configure
assert_eq "0" "$(runuser_calls)" "runuser calls"
assert_eq "1" "$(log_lines)" "log lines"
assert_eq "0" "$RC" "block exit"

case_hdr "[R4-T11] PKEXEC_UID of root, or of an unknown uid, identifies no account"
for uid in 0 4242; do
  new_case; run_block PKEXEC_UID=$uid -- configure
  assert_eq "0" "$(runuser_calls)" "runuser calls for $uid"
  assert_eq "1" "$(log_lines)" "log lines for $uid"
  assert_eq "0" "$RC" "block exit for $uid"
done

case_hdr "[R4-T12] no SUDO_USER and no PKEXEC_UID identifies no account"
new_case; run_block -- configure
assert_eq "0" "$(runuser_calls)" "runuser calls"
assert_eq "1" "$(log_lines)" "log lines"
assert_eq "0" "$RC" "block exit"

case_hdr "[R4-T13] called with anything but configure, the block does nothing"
for args in abort-upgrade triggered ""; do
  new_case
  if [[ -n "$args" ]]; then run_block SUDO_USER=alice -- "$args"; else run_block SUDO_USER=alice --; fi
  assert_eq "0" "$(runuser_calls)" "runuser calls for '$args'"
  [[ ! -e "$LOG" ]] && pass "no log for '$args'" || fail "a log was written for '$args'"
  assert_eq "0" "$RC" "block exit for '$args'"
done

case_hdr "[R4-T14] a successful setup appends one entry with UTC time, account, summary and status"
new_case; echo "earlier" > "$LOG"; cli_standin 0 "setup: 135 files written" '{"ok": true}'
run_block SUDO_USER=alice STUB_RUNUSER_EXEC=1 -- configure
assert_eq "earlier" "$(head -1 "$LOG")" "first log line"
entry="$(tail -n +2 "$LOG")"
[[ "$entry" =~ [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z ]] && pass "UTC timestamp" || fail "no UTC timestamp in: $entry"
assert_contains "alice" "$entry" "entry"
assert_contains "setup: 135 files written" "$entry" "entry"
assert_contains "status 0" "$entry" "entry"

case_hdr "[R4-T15] the JSON envelope never reaches the log or the terminal"
assert_lacks '"ok"' "$(cat "$LOG")" "log"
assert_lacks '"ok"' "$(cat "$T/out" "$T/err")" "terminal output"

case_hdr "[R4-T20] a successful setup prints no failure message"
assert_lacks "cfab setup" "$(cat "$T/out" "$T/err")" "terminal output"
assert_lacks "$LOG" "$(cat "$T/out" "$T/err")" "terminal output"

case_hdr "[R4-T16] a newly created log has mode 0644"
new_case; (umask 077; run_block SUDO_USER=alice -- configure)
assert_eq "644" "$(stat -c %a "$LOG" 2>/dev/null)" "log mode"

case_hdr "[R4-T24] a link planted at the log path is not followed: its target keeps its mode and content"
for dangling in 0 1; do
  new_case; echo "secret" > "$T/target"; chmod 600 "$T/target"
  [[ $dangling -eq 1 ]] && rm "$T/target"
  ln -s "$T/target" "$LOG"
  run_block SUDO_USER=alice -- configure
  assert_eq "0" "$RC" "block exit (dangling $dangling)"
  if [[ $dangling -eq 1 ]]; then
    [[ ! -e "$T/target" ]] && pass "no file created at the link target" || fail "a file was created at the link target"
  else
    assert_eq "600 secret" "$(stat -c %a "$T/target") $(cat "$T/target")" "link target"
  fi
done

case_hdr "[R4-T25] an existing log with another mode is reset to 0644 and appended to"
new_case; echo "earlier" > "$LOG"; chmod 600 "$LOG"
run_block SUDO_USER=alice -- configure
assert_eq "644" "$(stat -c %a "$LOG")" "log mode"
assert_eq "earlier" "$(head -1 "$LOG")" "first log line"
assert_contains "setup for alice" "$(cat "$LOG")" "log"

case_hdr "[R4-T17] a CLI that exits non-zero gives exit 0, a logged status and the one-line message"
new_case; cli_standin 3 "store path is not a directory" ""
run_block SUDO_USER=alice STUB_RUNUSER_EXEC=1 -- configure
assert_eq "0" "$RC" "block exit"
assert_contains "status 3" "$(cat "$LOG")" "log"
assert_contains "store path is not a directory" "$(cat "$LOG")" "log"
term="$(cat "$T/out" "$T/err")"
assert_eq "1" "$(printf '%s\n' "$term" | grep -c .)" "terminal line count"
for word in alice installed "cfab setup" "$LOG"; do assert_contains "$word" "$term" "terminal line"; done

case_hdr "[R4-T18] a missing CLI gives exit 0, a logged status and the one-line message"
new_case; rm -f "$CLI"; run_block SUDO_USER=alice -- configure
assert_eq "0" "$RC" "block exit"
status="$(grep -o 'status [0-9]*' "$LOG" | awk '{print $2}')"
[[ -n "$status" && "$status" -ne 0 ]] && pass "logged status $status" || fail "no non-zero status in the log"
term="$(cat "$T/out" "$T/err")"
for word in alice "cfab setup" "$LOG"; do assert_contains "$word" "$term" "terminal line"; done

case_hdr "[R4-T19] an expired timeout gives exit 0, a logged status and the one-line message"
new_case; run_block SUDO_USER=alice STUB_TIMEOUT_RC=124 -- configure
assert_eq "0" "$RC" "block exit"
assert_contains "status 124" "$(cat "$LOG")" "log"
term="$(cat "$T/out" "$T/err")"
for word in alice "$LOG"; do assert_contains "$word" "$term" "terminal line"; done

case_hdr "[R4-T21] the block leaves the earlier part's exit status as it found it"
new_case; { printf '#!/bin/bash\n(exit 1)\n'; cat "$T/block.sh"; } > "$T/script.sh"; cp "$T/script.sh" "$T/block.sh"
run_block SUDO_USER=alice -- configure
assert_eq "1" "$RC" "script exit after a failing earlier line"
assert_eq "1" "$(runuser_calls)" "runuser calls"
new_case; { printf '#!/bin/bash\n(exit 0)\n'; cat "$T/block.sh"; } > "$T/script.sh"; cp "$T/script.sh" "$T/block.sh"
cli_standin 3 "refused" ""
run_block SUDO_USER=alice STUB_RUNUSER_EXEC=1 -- configure
assert_eq "0" "$RC" "script exit after a passing earlier line and a failing CLI"

case_hdr "[R4-T22] the block changes no shell option of the script it joins"
text="$(cat "$BLOCK")"
for word in "set -e" "set -u" "set -o" "set +" "shopt" "exit 0"; do assert_lacks "$word" "$text" "block"; done

case_hdr "[R4-T23] the block holds no letters-only brace expansion that the macro expander would reject"
if grep -nE '\$\{[A-Za-z]+\}' "$BLOCK"; then fail "letters-only brace expansion found"; else pass "no letters-only brace expansion"; fi

echo
echo "passed: $PASS  failed: $FAIL"
[[ $FAIL -eq 0 ]]
