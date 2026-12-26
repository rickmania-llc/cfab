#!/usr/bin/env bash
# One case of container-check.sh, run as root inside a fresh test container. Prints PASS or FAIL lines;
# exit 0 = the case passed. Accounts: alice (passwordless sudo) and bob.
#
# Usage: container-cases.sh CASE NEW_DEB OLD_DEB NEW_VERSION OLD_VERSION

set -uo pipefail

CASE="$1"; NEW="$2"; OLD="$3"; NEW_V="$4"; OLD_V="$5"
LOG=/var/log/cfab-desktop-setup.log
INSTALL_ROOT="/opt/CFAB Desktop"
FAILED=0
ok()  { echo "  ok   $CASE $1"; }
bad() { echo "  FAIL $CASE $1"; FAILED=1; }
check() { local label="$1"; shift; if "$@"; then ok "$label"; else bad "$label"; fi; }
as() { local user="$1"; shift; runuser -l "$user" -c "$*"; }
apt_as_alice() { as alice "sudo DEBIAN_FRONTEND=noninteractive apt-get install -y $1" > /tmp/apt.out 2>&1; }
record_version() { sed -n 's/.*"cli_version": "\([^"]*\)".*/\1/p' "/home/$1/.cfab-branches/_setup/record.json" 2>/dev/null | head -1; }
check_state() { local got; got="$(as "$1" 'cfab setup --check 2>/dev/null' | grep -m1 -o '"state": "[a-z_]*"')"; [[ "$got" == "\"state\": \"$2\"" ]]; }
installed_version() { dpkg-query -W -f='${Version}' "$1" 2>/dev/null; }
is_installed() { [[ "$(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null)" == installed ]]; }
set_up_ok() {
  local h="/home/$1"
  [[ -L "$h/.cfab" && -d "$h/.cfab-branches" && -f "$h/.cfab-branches/_setup/record.json" ]] \
    && compgen -G "$h/.claude/agents/*.md" >/dev/null && compgen -G "$h/.claude/skills/*/SKILL.md" >/dev/null
}

case "$CASE" in
  C1)
    before="$(cat /home/alice/.bashrc /home/alice/.profile 2>/dev/null | sha256sum)"
    check "apt exits 0" apt_as_alice "$NEW"
    check "alice has the store link, branches root, record, agents and skills" set_up_ok alice
    check "setup --check as alice answers current" check_state alice current
    if /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
      check "alice has the session helper" test -f /home/alice/.local/share/cfab/sessions/run.py
    else
      check "without Python 3.10 alice has no session helper" test ! -e /home/alice/.local/share/cfab/sessions
    fi
    check "alice's start-up files are unchanged" test "$(cat /home/alice/.bashrc /home/alice/.profile 2>/dev/null | sha256sum)" = "$before"
    check "no file under alice's home is owned by root" test -z "$(find /home/alice ! -user alice)"
    check "root's home has no store" test ! -e /root/.cfab
    check "cfab --version from a new login shell" test "$(as alice 'cfab --version')" = "cfab, version $NEW_V"
    check "/usr/bin/cfab-desktop resolves" test -e "$(readlink -f /usr/bin/cfab-desktop)"
    if [[ -L /proc/self/ns/user ]] && unshare --user true 2>/dev/null; then want=755; else want=4755; fi
    check "chrome-sandbox mode is $want" test "$(stat -c %a "$INSTALL_ROOT/chrome-sandbox")" = "$want"
    check "the log has the run" grep -q "setup for alice exited with status 0" "$LOG"
    # The image installs only what the package asks for, so a library it forgot to ask for shows here.
    missing="$(ldd "$INSTALL_ROOT/cfab-desktop" | awk '/not found/{print $1}' | xargs)"
    check "the app finds every library it needs (missing: ${missing:-none})" test -z "$missing"
    ;;
  C2)
    check "the container has no network but loopback" test "$(ls /sys/class/net)" = lo
    check "offline install exits 0" apt_as_alice "$NEW"
    check "the setup it ran succeeded" grep -q "setup for alice exited with status 0" "$LOG"
    as alice 'mkdir -p ~/.cfab/knowledge && cp -R /check/knowledge/. ~/.cfab/knowledge/'
    out="$(as alice 'cfab rebuild 2>/dev/null')"
    check "rebuild" grep -q '"ok": true' <<<"$out"
    out="$(as alice 'cfab search "how often are the plants given water" --mode semantic 2>/dev/null')"
    check "semantic search without degraded" bash -c '[[ "$1" == *"\"mode\": \"semantic\""* && "$1" != *"\"result_count\": 0"* && "$1" != *"\"degraded\": true"* ]]' _ "$out"
    ;;
  C3)
    as alice 'touch ~/.cfab'
    check "apt exits 0" apt_as_alice "$NEW"
    check "the package is installed" is_installed cfab-desktop
    check "the terminal output holds the one-line message" grep -q "CFAB Desktop is installed, but setting up CFAB for alice failed" /tmp/apt.out
    check "the log holds the refusal" grep -Eq "setup for alice exited with status [1-9]" "$LOG"
    ;;
  C4)
    find /home /root | sort > /tmp/before
    check "apt from a root shell exits 0" bash -c "DEBIAN_FRONTEND=noninteractive apt-get install -y '$NEW' > /tmp/apt.out 2>&1"
    find /home /root | sort > /tmp/after
    check "no home directory gains a file" diff -q /tmp/before /tmp/after
    check "the log says no account was identified" grep -q "no invoking account identified" "$LOG"
    check "setup --check as alice answers never_set_up" check_state alice never_set_up
    ;;
  C5)
    check "install as alice" apt_as_alice "$NEW"
    check "bob has no store" test ! -e /home/bob/.cfab
    check "setup --check as bob answers never_set_up" check_state bob never_set_up
    check "cfab setup as bob succeeds" bash -c "runuser -l bob -c 'cfab setup' >/dev/null 2>&1"
    check "bob is then current" check_state bob current
    ;;
  C7)
    check "the older deb installs as alice" apt_as_alice "$OLD"
    check "bob sets up with the older CLI" bash -c "runuser -l bob -c 'cfab setup' >/dev/null 2>&1"
    check "the newer deb installs as alice" apt_as_alice "$NEW"
    check "cfab --version shows the new version" test "$(as alice 'cfab --version')" = "cfab, version $NEW_V"
    check "alice's record shows the new version" test "$(record_version alice)" = "$NEW_V"
    check "setup --check as alice answers current" check_state alice current
    check "bob's record still shows the old version" test "$(record_version bob)" = "$OLD_V"
    ;;
  C8)
    mkdir -p /tmp/standin/DEBIAN
    printf 'Package: cfab-desktop\nVersion: 0.1.1399\nArchitecture: amd64\nMaintainer: check <check@example.invalid>\nDescription: stand-in for the old numbering\n' \
      > /tmp/standin/DEBIAN/control
    dpkg-deb --build /tmp/standin /tmp/standin.deb >/dev/null 2>&1
    check "the stand-in 0.1.1399 installs" bash -c "dpkg -i /tmp/standin.deb >/dev/null 2>&1"
    check "apt-get install replaces it with no downgrade option" bash -c "DEBIAN_FRONTEND=noninteractive apt-get install -y '$NEW' >/dev/null 2>&1"
    check "the installed version is $NEW_V" test "$(installed_version cfab-desktop)" = "$NEW_V"
    ;;
  C9)
    check "install as alice" apt_as_alice "$NEW"
    check "an epic is created" bash -c "runuser -l alice -c 'cfab create-epic keep-me \"Keep me\"' >/dev/null 2>&1"
    check "apt-get remove exits 0" bash -c "DEBIAN_FRONTEND=noninteractive apt-get remove -y cfab-desktop >/dev/null 2>&1"
    check "/usr/bin/cfab is gone" test ! -e /usr/bin/cfab -a ! -L /usr/bin/cfab
    check "/usr/bin/cfab-desktop is gone" test ! -e /usr/bin/cfab-desktop -a ! -L /usr/bin/cfab-desktop
    check "/opt/CFAB Desktop is gone" test ! -e "$INSTALL_ROOT"
    check "the epic is still there" test -f /home/alice/.cfab/planning/epics/keep-me/epic.json
    check "the branches root is still there" test -d /home/alice/.cfab-branches
    check "the agents and skills are still there" bash -c 'compgen -G "/home/alice/.claude/agents/*.md" >/dev/null && compgen -G "/home/alice/.claude/skills/*/SKILL.md" >/dev/null'
    check "the log is still there" test -s "$LOG"
    ;;
  C10)
    check "install as alice" apt_as_alice "$NEW"
    mkdir -p /opt/no-python-bin
    check "the smoke checks pass with no Python on PATH" bash -c \
      "runuser -u alice -- env CLI_SMOKE_PATH=/opt/no-python-bin bash /check/cli-smoke.sh /usr/bin/cfab '$NEW_V' /check/knowledge"
    times=()
    for _ in $(seq 15); do
      start=$(date +%s%N)
      runuser -u alice -- env -i HOME=/home/alice PATH=/opt/no-python-bin LANG=C.UTF-8 /usr/bin/cfab context status >/dev/null 2>&1
      times+=($(( ($(date +%s%N) - start) / 1000000 )))
    done
    median="$(printf '%s\n' "${times[@]}" | sort -n | sed -n 8p)"
    echo "  median context status start-up: ${median} ms (15 runs)"
    check "the median is at most 500 ms" test "$median" -le 500
    ;;
  *) bad "unknown case"; ;;
esac
exit "$FAILED"
