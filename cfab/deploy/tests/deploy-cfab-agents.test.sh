#!/usr/bin/env bash
# Regression harness for deploy-cfab-agents.sh: its wiring of cfab setup,
# stage 1, the frozen pipeline versions and the model step. What setup deploys,
# keeps, prunes, checks and removes is tested by the CLI suite.
#
# Every case runs against a throwaway $HOME with stubs first on PATH, so this can
# never reach the live ~/.claude install or the installed cfab.
# Dependencies: bash, coreutils, python3 — the same set the installer needs.
#
# Usage: ./deploy-cfab-agents.test.sh    (exit 0 = all passed)

set -uo pipefail

TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
DEPLOY_DIR="$(cd "$TEST_DIR/.." && pwd)"
SCRIPT="$DEPLOY_DIR/deploy-cfab-agents.sh"
SKILLS_SRC="$DEPLOY_DIR/claude-skills"
AGENTS_SRC="$DEPLOY_DIR/claude-agents"

PASS=0; FAIL=0; SKIP=0
CURRENT=""

# Every sandbox is registered before it is used, so an interrupt or an unbound-variable
# trip cannot leave a full $HOME skeleton behind in $TMPDIR.
SANDBOXES=()
cleanup() { [[ ${#SANDBOXES[@]} -gt 0 ]] && rm -rf "${SANDBOXES[@]}"; }
trap cleanup EXIT INT TERM

pass()   { PASS=$((PASS + 1)); echo "  [ok]   $1"; }
fail()   { FAIL=$((FAIL + 1)); echo "  [FAIL] $CURRENT: $1" >&2; }
skip()   { SKIP=$((SKIP + 1)); echo "  [skip] $CURRENT: $1"; }
case_hdr() { CURRENT="$1"; echo; echo "--- $1"; }

assert_absent()  { [[ ! -e "$1" ]] && pass "absent: $1" || fail "expected absent: $1"; }
assert_present() { [[ -e "$1" ]] && pass "present: $1" || fail "expected present: $1"; }
assert_eq() {
  # assert_eq <expected> <actual> <label>
  [[ "$1" == "$2" ]] && pass "$3 == $1" || fail "$3: expected '$1', got '$2'"
}
assert_num() {
  # Numeric counts: BSD `wc -l` pads with spaces, which a string compare would trip over.
  [[ "$2" -eq "$1" ]] 2>/dev/null && pass "$3 == $1" || fail "$3: expected '$1', got '$2'"
}

# ---------------------------------------------------------------------------

echo "Harness: $SCRIPT"

# A case that sets no home of its own must still land in a throwaway one, never the invoker's.
INVOKING_HOME="${HOME:-}"
unset CFAB_DIR CODEX_HOME CLAUDE_CONFIG_DIR
HARNESS_HOME="$(mktemp -d)" || { echo "mktemp -d failed" >&2; exit 1; }
SANDBOXES+=("$HARNESS_HOME")
export HOME="$HARNESS_HOME"

case_hdr "[R1-T30] a case without its own home runs in a throwaway home with the overrides unset"
assert_eq "unset" "${CFAB_DIR-unset}" "CFAB_DIR"
assert_eq "unset" "${CODEX_HOME-unset}" "CODEX_HOME"
assert_eq "unset" "${CLAUDE_CONFIG_DIR-unset}" "CLAUDE_CONFIG_DIR"
if [[ "$HOME" != "$INVOKING_HOME" ]]; then pass "HOME is not the invoking home"; else fail "HOME is the invoking home"; fi
registered=no
for s in "${SANDBOXES[@]}"; do [[ "$s" == "$HOME" ]] && registered=yes; done
assert_eq "yes" "$registered" "HOME registered for removal"


# Stubs come first on PATH for the whole file, so no case can reach the installed cfab, pipx or claude.
STUB_BIN="$(mktemp -d)"; SANDBOXES+=("$STUB_BIN")
CLI_VENV_PY="${CFAB_TEST_CLI_PY:-$(cd "$DEPLOY_DIR/.." && pwd)/cfab-cli/.venv/bin/python}"
# The invoking user's site, so the real verb still finds its packages from a throwaway home.
CLI_USER_BASE=""
[[ -x "$CLI_VENV_PY" ]] && CLI_USER_BASE="$(HOME="$INVOKING_HOME" "$CLI_VENV_PY" -c 'import site; print(site.getuserbase())' 2>/dev/null || true)"
export INVOKING_HOME CLI_VENV_PY CLI_USER_BASE
# Every STUB_* knob defaults to the stubs' original behaviour, so older cases see no change.
cat > "$STUB_BIN/pipx" <<'STUB'
#!/usr/bin/env bash
echo "pipx $*" >> "${PIPX_LOG:-/dev/null}"
if [[ "${1:-}" == "environment" ]]; then
  if [[ "$*" == *PIPX_BIN_DIR* ]]; then
    echo "${STUB_PIPX_BIN_DIR:-/nonexistent-pipx-venvs}"
  else
    echo "${STUB_PIPX_VENVS:-/nonexistent-pipx-venvs}"
  fi
fi
[[ "${1:-}" == "uninstall" ]] && exit "${STUB_PIPX_UNINSTALL_RC:-0}"
exit 0
STUB
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB_BIN/claude"
printf '#!/usr/bin/env bash\necho "codex 1.0.0"\n' > "$STUB_BIN/codex"
# setup answers STUB_SETUP_OUT when set; with STUB_SETUP_REAL it runs the real verb, in a throwaway home only.
cat > "$STUB_BIN/cfab" <<'STUB'
#!/usr/bin/env bash
[[ -n "${CFAB_LOG:-}" ]] && echo "${CFAB_LOG_TAG:-cfab} $*" >> "$CFAB_LOG"
if [[ "${1:-}" == "setup" ]]; then
  if [[ -n "${STUB_SETUP_REAL:-}" && -z "${STUB_SETUP_OUT+set}" && -x "$CLI_VENV_PY" \
        && -n "${HOME:-}" && "$HOME" != "$INVOKING_HOME" ]]; then
    export CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
    exec env -u PYTHONPATH PYTHONUSERBASE="$CLI_USER_BASE" "$CLI_VENV_PY" -m cfab_cli.cli "$@"
  fi
  if [[ -n "${STUB_SETUP_OUT+set}" ]]; then
    [[ -n "$STUB_SETUP_OUT" ]] && printf '%s\n' "$STUB_SETUP_OUT"
    exit "${STUB_SETUP_RC:-0}"
  fi
  if [[ "$*" == *--check* ]]; then
    echo '{"ok": true, "verb": "setup", "data": {"state": "current", "differences": []}}'
  else
    echo '{"ok": true, "verb": "setup", "post_cascade": {"statuses": {"store": "unchanged", "claude": "unchanged", "codex": "not_selected", "record": "unchanged"}, "files_touched": [], "skipped": [], "warnings": []}}'
  fi
  exit 0
fi
out=""; rc=0
case "$*" in
  "model fetch"*)           out="${STUB_FETCH_OUT:-}"; rc="${STUB_FETCH_RC:-0}" ;;
  "model status --verify"*) out="${STUB_STATUS_OUT:-}" ;;
esac
printf '%s\n' "${out:-cfab 9.9.9}"
exit "$rc"
STUB
chmod +x "$STUB_BIN/pipx" "$STUB_BIN/claude" "$STUB_BIN/cfab" "$STUB_BIN/codex"
export PATH="$STUB_BIN:$PATH"

# The cases that run the real verb need the CLI's test environment; without it they are skipped.
real_verb_guard() {
  [[ -x "$CLI_VENV_PY" ]] && return 0
  skip "CLI test environment missing at $CLI_VENV_PY (create cfab/cfab-cli/.venv to run the real verb)"
  return 1
}

make_home() {
  local h
  h="$(mktemp -d)" || { echo "mktemp -d failed" >&2; exit 1; }
  [[ -n "$h" && -d "$h" ]] || { echo "mktemp -d produced no directory" >&2; exit 1; }
  SANDBOXES+=("$h")
  echo "$h"
}

MISSING=""
for tool in pipx claude python3; do
  command -v "$tool" >/dev/null 2>&1 || MISSING="$MISSING $tool"
done

case_hdr "syntax gate"
if bash -n "$SCRIPT"; then pass "bash -n clean"; else fail "bash -n reported a syntax error"; fi

# --- M-10 / W-1: a skill-less checkout must not report success --------------
case_hdr "a deploy that discovers no skills fails loudly"
if [[ -n "$MISSING" ]]; then
  skip "pre-flight tooling unavailable:$MISSING"
else
  # A source tree whose claude-skills/ holds no SKILL.md — a sparse checkout, a
  # broken export-ignore, a partial rsync. Everything else is symlinked through.
  FAKE="$(mktemp -d)"
  mkdir -p "$FAKE/cfab/deploy/claude-skills" "$FAKE/cfab/cfab-cli"
  cp -f "$SCRIPT" "$FAKE/cfab/deploy/"
  ln -s "$AGENTS_SRC" "$FAKE/cfab/deploy/claude-agents"
  ln -s "$DEPLOY_DIR/cfab" "$FAKE/cfab/deploy/cfab"
  H="$(make_home)"
  OUT="$(HOME="$H" bash "$FAKE/cfab/deploy/$(basename "$SCRIPT")" 2>&1)"; RC=$?
  assert_eq 1 "$RC" "exit code on zero discovered skills"
  [[ "$OUT" != *"=== Done ==="* ]] && pass "did not report Done" || fail "reported success anyway"
  # Pin the case to the behaviour it names rather than to any exit-1 path.
  [[ "$OUT" == *"no skills discovered under"* ]] && pass "named the missing skills" || fail "no 'no skills discovered' message"
  # It has to fail in pre-flight: bailing at Stage 3 would strand deployed agents
  # in an unwritten manifest, which --uninstall then cannot clean up.
  [[ "$OUT" != *"Stage 1"* ]] && pass "aborted before Stage 1 mutated anything" || fail "reached Stage 1 before failing"
  assert_num 0 "$(find "$H/.claude/agents" -type f 2>/dev/null | wc -l)" "agents deployed by the failed run"
  rm -rf "$FAKE" "$H"
fi

# ---------------------------------------------------------------------------
# The real store layout:
# ~/.cfab -> a registered branch dir whose templates/ is the shared templates dir.

make_store_sandbox() {
  local h
  h="$(mktemp -d)" || { echo "mktemp -d failed" >&2; exit 1; }
  SANDBOXES+=("$h")
  mkdir -p "$h/.claude/skills" "$h/.claude/agents" "$h/.cfab-branches/_shared/templates" "$h/.cfab-branches/main"
  ln -s ../_shared/templates "$h/.cfab-branches/main/templates"
  ln -s "$h/.cfab-branches/main" "$h/.cfab"
  printf '%s\n' '{"version": 1, "active_branch": "main", "branches": [{"name": "main", "created_at": "2026-01-01T00:00:00+00:00", "description": null}]}' \
    > "$h/.cfab-branches/metadata.json"
  echo "$h"
}

normal_deploy() {
  # normal_deploy <home> [extra args...]  (PATH_OVERRIDE selects the PATH)
  local h="$1"; shift
  HOME="$h" PATH="${PATH_OVERRIDE:-$STUB_BIN:$PATH}" PIPX_LOG="${PIPX_LOG:-/dev/null}" STUB_SETUP_REAL=1 \
    bash "$SCRIPT" --yes "$@" 2>&1
}

# A committed copy of the current deploy tree in its own repo, so the dirty flag
# is tested without touching this checkout. Prints the copy's deploy dir.
make_source_repo() {
  local r
  r="$(mktemp -d)" || { echo "mktemp -d failed" >&2; exit 1; }
  SANDBOXES+=("$r")
  mkdir -p "$r/cfab/deploy" "$r/cfab/cfab-cli"
  ( cd "$DEPLOY_DIR" && tar --exclude=__pycache__ -cf - . ) | ( cd "$r/cfab/deploy" && tar -xf - )
  echo "outside the deploy tree" > "$r/README.md"
  echo "keep" > "$r/cfab/cfab-cli/README.md"
  git -C "$r" init -q -b main
  git -C "$r" add -A
  git -C "$r" -c user.name=T -c user.email=t@example.com -c commit.gpgsign=false commit -q --no-verify -m "source"
  echo "$r/cfab/deploy"
}

deploy_from() {
  # deploy_from <deploy dir> <home> [extra args...]
  local src="$1" h="$2"; shift 2
  HOME="$h" PATH="$STUB_BIN:$PATH" STUB_SETUP_REAL=1 bash "$src/deploy-cfab-agents.sh" --yes "$@" 2>&1
}

# Embedding-model cases point XDG_DATA_HOME into their sandbox, so no message or check can name the real model.

# A PATH with the pipx and claude stubs and every system tool except cfab.
NOCFAB_BIN="$(mktemp -d)"; SANDBOXES+=("$NOCFAB_BIN")
cp -f "$STUB_BIN/pipx" "$STUB_BIN/claude" "$NOCFAB_BIN/"
for tool in /usr/local/bin/* /usr/bin/* /bin/*; do
  name="$(basename "$tool")"
  [[ "$name" == cfab || -e "$NOCFAB_BIN/$name" ]] && continue
  ln -s "$tool" "$NOCFAB_BIN/$name" 2>/dev/null || true
done

model_run() {
  # model_run <home> [args...]  — the script with the stubs, a sandboxed data dir and both logs
  local h="$1"; shift
  HOME="$h" XDG_DATA_HOME="$h/xdg" PATH="${PATH_OVERRIDE:-$STUB_BIN:$PATH}" STUB_SETUP_REAL=1 \
    PIPX_LOG="${PIPX_LOG:-/dev/null}" CFAB_LOG="${CFAB_LOG:-}" bash "$SCRIPT" "$@" 2>&1
}

fetch_envelope() {
  # fetch_envelope <action> <path>
  printf '{"ok": true, "verb": "model fetch", "post_cascade": {"statuses": {}, "files_touched": [], "action": "%s", "path": "%s"}}' "$1" "$2"
}

status_envelope() {
  # status_envelope <available> <verified> <source>
  printf '{"ok": true, "verb": "model status", "data": {"available": %s, "verified": %s, "source": "%s", "path": "/sandbox/model"}}' "$1" "$2" "$3"
}

torch_venvs() {
  # torch_venvs <home> <package dir or ""> — a pipx venvs root whose cfab-cli env holds that package
  local site="$1/venvs/cfab-cli/lib/python3.12/site-packages"
  mkdir -p "$site"
  [[ -n "$2" ]] && mkdir -p "$site/$2"
  echo "$1/venvs"
}

line_no() { grep -n -F -- "$2" "$1" | head -1 | cut -d: -f1; }

case_hdr "[R9-T1] the script names neither the CPU-torch index nor the extra"
for banned in "download.pytorch.org" "[search]" "CPU_TORCH_INDEX" "extra-index-url"; do
  grep -qF -- "$banned" "$SCRIPT" && fail "script still contains $banned" || pass "no $banned"
done

case_hdr "[R9-T2] the old prefetch is gone"
for banned in "stage1_prefetch_model" "SentenceTransformer" "sentence_transformers" "HF cache" "download on first"; do
  grep -qF -- "$banned" "$SCRIPT" && fail "script still contains $banned" || pass "no $banned"
done

case_hdr "[R9-T3] a normal deploy installs the CLI with no extra and no pip args"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"
OUT="$(PIPX_LOG="$LOG" model_run "$H" --yes)"; RC=$?
assert_eq 0 "$RC" "deploy exit code"
INSTALL="$(grep -E '^pipx install --force ' "$LOG" | head -1)"
[[ "$INSTALL" == *"cfab/cfab-cli" ]] && pass "install line ends with the CLI dir" || fail "install line: '$INSTALL'"
for banned in "--pip-args" "extra-index-url" "[search]"; do
  [[ "$INSTALL" != *"$banned"* ]] && pass "install line has no $banned" || fail "install line has $banned"
done

case_hdr "[R9-T4] a dry run shows the plain install and the model step and downloads nothing"
H="$(make_store_sandbox)"; CLOG="$H/cfab.log"; : > "$CLOG"
OUT="$(CFAB_LOG="$CLOG" model_run "$H" --dry-run)"
INSTALL="$(grep -F 'pipx install --force' <<< "$OUT" | head -1)"
[[ "$INSTALL" == *"cfab/cfab-cli"* && "$INSTALL" != *"[search]"* ]] && pass "dry run shows the plain install" || fail "install line: '$INSTALL'"
grep -F '[DRY RUN]' <<< "$OUT" | grep -qF 'cfab model fetch' && pass "planned model step" || fail "no planned 'cfab model fetch'"
grep -qF 'model fetch' "$CLOG" && fail "dry run called model fetch" || pass "no model fetch call"

case_hdr "[R9-T5] a normal deploy runs model fetch exactly once, after the install"
H="$(make_store_sandbox)"; LOG="$H/shared.log"; : > "$LOG"
MODEL_PATH="$H/xdg/cfab/models/all-MiniLM-L6-v2"
OUT="$(PIPX_LOG="$LOG" CFAB_LOG="$LOG" STUB_FETCH_OUT="$(fetch_envelope fetched "$MODEL_PATH")" model_run "$H" --yes)"
assert_num 1 "$(grep -c '^cfab model fetch' "$LOG")" "model fetch calls"
FETCH_AT="$(line_no "$LOG" "cfab model fetch")"; INSTALL_AT="$(line_no "$LOG" "pipx install --force")"
[[ -n "$FETCH_AT" && -n "$INSTALL_AT" && "$FETCH_AT" -gt "$INSTALL_AT" ]] && pass "fetch after install" || fail "fetch at '$FETCH_AT', install at '$INSTALL_AT'"

case_hdr "[R9-T6] a successful fetch reports the action and the path"
[[ "$OUT" == *"fetched"* && "$OUT" == *"$MODEL_PATH"* ]] && pass "reported fetched and the path" || fail "no action/path in output"
grep -F '[warn]' <<< "$OUT" | grep -qF 'cfab model fetch' && fail "warned about cfab model fetch" || pass "no fetch warning"

case_hdr "[R9-T7] an already_present answer is reported as such"
H="$(make_store_sandbox)"
OUT="$(STUB_FETCH_OUT="$(fetch_envelope already_present "$H/xdg/cfab/models/all-MiniLM-L6-v2")" model_run "$H" --yes)"; RC=$?
[[ "$OUT" == *"already_present"* ]] && pass "reported already_present" || fail "no already_present in output"
assert_eq 0 "$RC" "deploy exit code"

case_hdr "[R9-T8] exit 0 with output that is not the envelope still counts as success"
H="$(make_store_sandbox)"
OUT="$(model_run "$H" --yes)"; RC=$?
assert_eq 0 "$RC" "deploy exit code"
grep -F '[warn]' <<< "$OUT" | grep -qF 'cfab model fetch' && fail "warned about cfab model fetch" || pass "no fetch warning"

case_hdr "[R9-T9] a failing fetch is a warning, the deploy continues and exits 0"
H="$(make_store_sandbox)"; CLOG="$H/cfab.log"; : > "$CLOG"
OUT="$(STUB_FETCH_RC=2 CFAB_LOG="$CLOG" model_run "$H" --yes)"; RC=$?
assert_eq 0 "$RC" "deploy exit code"
grep -F '[warn]' <<< "$OUT" | grep -F 'cfab model fetch' | grep -qF 'keyword' && pass "warning names the fetch and keyword" || fail "no fetch warning naming keyword"
# The deploy continued past the fetch: it reached setup, and with the real verb setup placed the skill.
grep -q '^cfab setup ' "$CLOG" && pass "the deploy went on to cfab setup" || fail "no setup call after the failed fetch"
[[ -x "$CLI_VENV_PY" ]] && assert_present "$H/.claude/skills/cfab/SKILL.md"

case_hdr "[R9-T10] no reachable cfab: the model step warns, then the deploy stops at setup with exit 1"
H="$(make_store_sandbox)"
OUT="$(PATH_OVERRIDE="$NOCFAB_BIN" model_run "$H" --yes)"; RC=$?
# Setup replaced the bash stages, so with no cfab at all nothing can be deployed.
assert_eq 1 "$RC" "deploy exit code"
grep -F '[warn]' <<< "$OUT" | grep -qF 'cfab model fetch' && pass "warning names cfab model fetch" || fail "no warning naming cfab model fetch"

case_hdr "[R9-T11] the CLI in pipx's bin directory is preferred over the one on PATH"
H="$(make_store_sandbox)"; CLOG="$H/cfab.log"; : > "$CLOG"
mkdir -p "$H/pipx-bin"
printf '#!/usr/bin/env bash\necho "pipx-bin $*" >> "$CFAB_LOG"\n' > "$H/pipx-bin/cfab"
chmod +x "$H/pipx-bin/cfab"
CFAB_LOG="$CLOG" CFAB_LOG_TAG=path STUB_PIPX_BIN_DIR="$H/pipx-bin" model_run "$H" --yes >/dev/null
grep -qF 'pipx-bin model fetch' "$CLOG" && pass "pipx-bin cfab ran the fetch" || fail "pipx-bin cfab not used"
grep -qF 'path model fetch' "$CLOG" && fail "PATH cfab ran the fetch" || pass "PATH cfab not used for the fetch"

case_hdr "[R9-T12] an environment holding torch is removed before the install"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"
PIPX_LOG="$LOG" STUB_PIPX_VENVS="$(torch_venvs "$H" torch)" model_run "$H" --yes >/dev/null
UNINSTALL_AT="$(line_no "$LOG" "pipx uninstall cfab-cli")"; INSTALL_AT="$(line_no "$LOG" "pipx install --force")"
[[ -n "$UNINSTALL_AT" && -n "$INSTALL_AT" && "$UNINSTALL_AT" -lt "$INSTALL_AT" ]] && pass "uninstall before install" || fail "uninstall at '$UNINSTALL_AT', install at '$INSTALL_AT'"

case_hdr "[R9-T13] an environment holding only sentence_transformers is removed too"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"
PIPX_LOG="$LOG" STUB_PIPX_VENVS="$(torch_venvs "$H" sentence_transformers)" model_run "$H" --yes >/dev/null
UNINSTALL_AT="$(line_no "$LOG" "pipx uninstall cfab-cli")"; INSTALL_AT="$(line_no "$LOG" "pipx install --force")"
[[ -n "$UNINSTALL_AT" && -n "$INSTALL_AT" && "$UNINSTALL_AT" -lt "$INSTALL_AT" ]] && pass "uninstall before install" || fail "uninstall at '$UNINSTALL_AT', install at '$INSTALL_AT'"

case_hdr "[R9-T14] a clean environment is not removed"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"
PIPX_LOG="$LOG" STUB_PIPX_VENVS="$(torch_venvs "$H" "")" model_run "$H" --yes >/dev/null
grep -q 'uninstall' "$LOG" && fail "ran an uninstall" || pass "no uninstall"
grep -qF 'pipx install --force' "$LOG" && pass "still installed" || fail "no install line"

case_hdr "[R9-T15] a failed uninstall is a warning and the install proceeds"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"
OUT="$(PIPX_LOG="$LOG" STUB_PIPX_UNINSTALL_RC=1 STUB_PIPX_VENVS="$(torch_venvs "$H" torch)" model_run "$H" --yes)"; RC=$?
grep -F '[warn]' <<< "$OUT" | grep -qF 'uninstall' && pass "warned about the uninstall" || fail "no uninstall warning"
UNINSTALL_AT="$(line_no "$LOG" "pipx uninstall cfab-cli")"; INSTALL_AT="$(line_no "$LOG" "pipx install --force")"
[[ -n "$UNINSTALL_AT" && -n "$INSTALL_AT" && "$INSTALL_AT" -gt "$UNINSTALL_AT" ]] && pass "install after the failed uninstall" || fail "uninstall at '$UNINSTALL_AT', install at '$INSTALL_AT'"
assert_eq 0 "$RC" "deploy exit code"

case_hdr "[R9-T16] a dry run with torch present prints the uninstall as planned and runs none"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"
OUT="$(PIPX_LOG="$LOG" STUB_PIPX_VENVS="$(torch_venvs "$H" torch)" model_run "$H" --dry-run)"
grep -F '[DRY RUN]' <<< "$OUT" | grep -qF 'pipx uninstall cfab-cli' && pass "planned uninstall" || fail "no planned uninstall"
grep -q 'uninstall' "$LOG" && fail "dry run ran an uninstall" || pass "no uninstall run"
grep -qF 'install --force' "$LOG" && fail "dry run ran an install" || pass "no install run"

legacy_venvs() {
  # legacy_venvs <home> <yes|no> — a pipx venvs root that holds a cfab-index environment, or none
  mkdir -p "$1/venvs"
  [[ "$2" == yes ]] && mkdir -p "$1/venvs/cfab-index/bin"
  echo "$1/venvs"
}

case_hdr "[R17-T2] a leftover cfab-index environment is uninstalled after the CLI install"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"
OUT="$(PIPX_LOG="$LOG" STUB_PIPX_VENVS="$(legacy_venvs "$H" yes)" model_run "$H" --yes)"; RC=$?
UNINSTALL_AT="$(line_no "$LOG" "pipx uninstall cfab-index")"; INSTALL_AT="$(line_no "$LOG" "pipx install --force")"
[[ -n "$UNINSTALL_AT" && -n "$INSTALL_AT" && "$UNINSTALL_AT" -gt "$INSTALL_AT" ]] && pass "uninstall after install" || fail "uninstall at '$UNINSTALL_AT', install at '$INSTALL_AT'"
grep -F 'cfab-index' <<< "$OUT" | grep -qiF 'removed' && pass "reported the removal" || fail "no removal reported"
assert_eq 0 "$RC" "deploy exit code"

case_hdr "[R17-T3] a dry run plans the cfab-index uninstall and runs none"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"
OUT="$(PIPX_LOG="$LOG" STUB_PIPX_VENVS="$(legacy_venvs "$H" yes)" model_run "$H" --dry-run)"
grep -F '[DRY RUN]' <<< "$OUT" | grep -qF 'pipx uninstall cfab-index' && pass "planned uninstall" || fail "no planned uninstall"
grep -q 'uninstall' "$LOG" && fail "dry run ran an uninstall" || pass "no uninstall run"

case_hdr "[R17-T4] with no cfab-index environment nothing is called or planned"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"
OUT="$(PIPX_LOG="$LOG" STUB_PIPX_VENVS="$(legacy_venvs "$H" no)" model_run "$H" --yes)"
grep -qF 'uninstall cfab-index' "$LOG" && fail "ran a cfab-index uninstall" || pass "no uninstall call"
grep -qF 'uninstall cfab-index' <<< "$OUT" && fail "output names a cfab-index uninstall" || pass "no uninstall line"

case_hdr "[R17-T5] a failed cfab-index uninstall is a warning and the deploy goes on"
H="$(make_store_sandbox)"; LOG="$H/pipx.log"; : > "$LOG"; CLOG="$H/cfab.log"; : > "$CLOG"
OUT="$(PIPX_LOG="$LOG" CFAB_LOG="$CLOG" STUB_PIPX_UNINSTALL_RC=1 STUB_PIPX_VENVS="$(legacy_venvs "$H" yes)" model_run "$H" --yes)"; RC=$?
grep -F '[warn]' <<< "$OUT" | grep -qF 'cfab-index' && pass "warned about the uninstall" || fail "no uninstall warning"
assert_eq 0 "$RC" "deploy exit code"
grep -q '^cfab setup ' "$CLOG" && pass "the deploy went on to cfab setup" || fail "no setup call after the failed uninstall"

deployed_sandbox() {
  local h
  h="$(make_store_sandbox)"
  model_run "$h" --yes >/dev/null
  echo "$h"
}

case_hdr "[R9-T17] --check runs model status --verify and prints ok for a verified model"
H="$(deployed_sandbox)"; CLOG="$H/cfab.log"; : > "$CLOG"
OUT="$(CFAB_LOG="$CLOG" STUB_STATUS_OUT="$(status_envelope true true user)" model_run "$H" --check)"; RC=$?
grep -qF 'model status --verify' "$CLOG" && pass "called model status --verify" || fail "no model status --verify call"
grep -F '[ok]' <<< "$OUT" | grep -F 'embedding model' | grep -qF 'user' && pass "ok line names the model and user" || fail "no ok line for the model"
assert_eq 0 "$RC" "check exit code"

case_hdr "[R9-T18] --check counts a missing model as drift"
OUT="$(STUB_STATUS_OUT="$(status_envelope false null user)" model_run "$H" --check)"; RC=$?
grep 'DRIFT' <<< "$OUT" | grep -qF 'embedding model' && pass "DRIFT line names the model" || fail "no model DRIFT line"
assert_eq 3 "$RC" "check exit code"

case_hdr "[R9-T19] --check counts a failed verification as drift"
OUT="$(STUB_STATUS_OUT="$(status_envelope true false user)" model_run "$H" --check)"; RC=$?
grep 'DRIFT' <<< "$OUT" | grep -qF 'embedding model' && pass "DRIFT line names the model" || fail "no model DRIFT line"
assert_eq 3 "$RC" "check exit code"

case_hdr "[R9-T19] --check names a forced fetch into the per-user copy only when that copy failed"
grep 'DRIFT' <<< "$OUT" | grep -qF -- '--dest' && fail "named --dest for the per-user copy" || pass "plain --force for the per-user copy"
OUT="$(STUB_STATUS_OUT="$(status_envelope true false package)" model_run "$H" --check)"
grep 'DRIFT' <<< "$OUT" | grep -qF -- "--force --dest /sandbox/model" && pass "named --dest for the package copy" || fail "no --dest for the package copy"

case_hdr "[R9-T18] --check with CFAB_MODEL_DIR set names a fetch into the override"
OUT="$(CFAB_MODEL_DIR=/sandbox/override STUB_STATUS_OUT="$(status_envelope false null override)" model_run "$H" --check)"
grep 'DRIFT' <<< "$OUT" | grep -qF -- "--dest /sandbox/override" && pass "named --dest for the override" || fail "no --dest for the override"
grep 'DRIFT' <<< "$OUT" | grep -qF 'unset CFAB_MODEL_DIR' && pass "offered unsetting the override" || fail "no unset advice"

case_hdr "[R9-T20] --check with a non-envelope answer reports unknown, not drift"
OUT="$(model_run "$H" --check)"; RC=$?
grep 'DRIFT' <<< "$OUT" | grep -qF 'embedding model' && fail "model counted as drift" || pass "no model DRIFT line"
grep -F 'embedding model' <<< "$OUT" | grep -qF 'unknown' && pass "reported the model state as unknown" || fail "no unknown model state"
assert_eq 0 "$RC" "check exit code"

case_hdr "[R9-T21] --check with no reachable cfab counts no model drift and exits 1: it cannot check"
OUT="$(PATH_OVERRIDE="$NOCFAB_BIN" model_run "$H" --check)"; RC=$?
grep 'DRIFT' <<< "$OUT" | grep -qF 'embedding model' && fail "model counted as drift" || pass "no model DRIFT line"
# With no cfab at all setup --check cannot run, so the check says it cannot check.
assert_eq 1 "$RC" "check exit code"

case_hdr "[R9-T22] --uninstall leaves the model in place and says where it is"
H="$(deployed_sandbox)"; MODEL_PATH="$H/xdg/cfab/models/all-MiniLM-L6-v2"
mkdir -p "$MODEL_PATH"; echo "model bytes" > "$MODEL_PATH/model.onnx"
CLOG="$H/cfab.log"; : > "$CLOG"
OUT="$(CFAB_LOG="$CLOG" model_run "$H" --uninstall --yes)"
grep -F 'embedding model' <<< "$OUT" | grep -F 'in place' | grep -qF "$MODEL_PATH" && pass "info line names the model path" || fail "no left-in-place line with $MODEL_PATH"
assert_present "$MODEL_PATH/model.onnx"

case_hdr "[R9-T24] --uninstall calls no CLI but cfab setup --remove"
assert_eq "" "$(grep -v -- '^cfab setup .*--remove' "$CLOG")" "other cfab calls during uninstall"

case_hdr "[R9-T23] --uninstall with XDG_DATA_HOME unset names the home-based model path"
H="$(deployed_sandbox)"
OUT="$(HOME="$H" PATH="$STUB_BIN:$PATH" env -u XDG_DATA_HOME bash "$SCRIPT" --uninstall --yes 2>&1)"
[[ "$OUT" == *"$H/.local/share/cfab/models/all-MiniLM-L6-v2"* ]] && pass "named the home-based path" || fail "no home-based model path"

case_hdr "[R9-T25] the script still passes the syntax gate"
bash -n "$SCRIPT" && pass "bash -n" || fail "bash -n failed"

# The wiring cases answer setup through the stub (STUB_SETUP_OUT) and read its call log; the real-verb ones run the CLI.

wire_run() {
  # wire_run <home> [args...]  — the script with the stubs, both logs and a sandboxed data dir
  local h="$1"; shift
  HOME="$h" XDG_DATA_HOME="$h/xdg" PIPX_LOG="${PIPX_LOG:-/dev/null}" CFAB_LOG="${CFAB_LOG:-}" \
    bash "$SCRIPT" "$@" 2>&1
}

setup_calls() { grep -E '^cfab setup( |$)' "$1" 2>/dev/null || true; }

error_envelope() {
  # error_envelope <code> <message>
  printf '{"ok": false, "verb": "setup", "error": {"code": "%s", "message": "%s"}}' "$1" "$2"
}

case_hdr "[R16-T1] the deploy script passes the syntax gate"
bash -n "$SCRIPT" && pass "bash -n clean" || fail "bash -n reported a syntax error"

case_hdr "[R16-T2] the script names neither cfab-branch init, pipx inject nor rsync"
for banned in "cfab-branch init" "pipx inject" "rsync"; do
  grep -qF -- "$banned" "$SCRIPT" && fail "script still contains $banned" || pass "no $banned"
done

case_hdr "[R16-T3] a normal deploy calls setup exactly once with the deploy directory and store,claude,sessions"
H="$(make_home)"; CLOG="$H/cfab.log"; : > "$CLOG"
OUT="$(CFAB_LOG="$CLOG" wire_run "$H" --yes)"; RC=$?
assert_eq 0 "$RC" "deploy exit code"
assert_num 1 "$(setup_calls "$CLOG" | wc -l)" "setup calls"
CALL="$(setup_calls "$CLOG")"
[[ "$CALL" == *"--payload $DEPLOY_DIR "* ]] && pass "payload is the script's directory" || fail "setup call: '$CALL'"
[[ "$CALL" == *"--components store,claude,sessions"* ]] && pass "components store,claude,sessions" || fail "setup call: '$CALL'"

case_hdr "[R16-T4] setup is called after the install of stage 1"
H="$(make_home)"; LOG="$H/shared.log"; : > "$LOG"
PIPX_LOG="$LOG" CFAB_LOG="$LOG" wire_run "$H" --yes >/dev/null
INSTALL_AT="$(line_no "$LOG" "pipx install --force")"; SETUP_AT="$(line_no "$LOG" "cfab setup")"
[[ -n "$INSTALL_AT" && -n "$SETUP_AT" && "$SETUP_AT" -gt "$INSTALL_AT" ]] && pass "setup after install" || fail "install at '$INSTALL_AT', setup at '$SETUP_AT'"

case_hdr "[R16-T5] the retired command files are removed and the journal-mode step runs after setup"
H="$(make_home)"; mkdir -p "$H/.claude/commands"
for name in cfab-index.md cfab-systems.md cfab-integrations.md; do echo old > "$H/.claude/commands/$name"; done
OUT="$(wire_run "$H" --yes)"
for name in cfab-index.md cfab-systems.md cfab-integrations.md; do assert_absent "$H/.claude/commands/$name"; done
SETUP_LINE="$(grep -n -F 'cfab setup (components' <<< "$OUT" | head -1 | cut -d: -f1)"
WAL_LINE="$(grep -n -F 'knowledge.db' <<< "$OUT" | tail -1 | cut -d: -f1)"
[[ -n "$SETUP_LINE" && -n "$WAL_LINE" && "$WAL_LINE" -gt "$SETUP_LINE" ]] && pass "journal-mode step after setup" || fail "setup at '$SETUP_LINE', journal mode at '$WAL_LINE'"

case_hdr "[R16-T6] --target codex makes one call with codex and runs no stage 1"
H="$(make_home)"; LOG="$H/pipx.log"; : > "$LOG"; CLOG="$H/cfab.log"; : > "$CLOG"
OUT="$(PIPX_LOG="$LOG" CFAB_LOG="$CLOG" wire_run "$H" --target codex --yes)"; RC=$?
assert_eq 0 "$RC" "exit code"
assert_num 1 "$(setup_calls "$CLOG" | wc -l)" "setup calls"
[[ "$(setup_calls "$CLOG")" == *"--components codex"* ]] && pass "components codex" || fail "setup call: '$(setup_calls "$CLOG")'"
# Finding the CLI may ask pipx where its bin directory is; nothing may be installed.
assert_eq "" "$(grep -v '^pipx environment ' "$LOG")" "pipx calls other than the bin-directory lookup"
[[ "$OUT" != *"Stage 0"* ]] && pass "no pre-flight tool check" || fail "pre-flight ran"

case_hdr "[R16-T7] --target both makes one call with store,claude,codex,sessions"
H="$(make_home)"; CLOG="$H/cfab.log"; : > "$CLOG"
CFAB_LOG="$CLOG" wire_run "$H" --target both --yes >/dev/null
assert_num 1 "$(setup_calls "$CLOG" | wc -l)" "setup calls"
[[ "$(setup_calls "$CLOG")" == *"--components store,claude,codex,sessions"* ]] && pass "components store,claude,codex,sessions" || fail "setup call: '$(setup_calls "$CLOG")'"
grep -qF "codex/deploy.py" "$SCRIPT" && fail "script still runs codex/deploy.py" || pass "the script does not run codex/deploy.py"
assert_absent "$H/.codex"

case_hdr "[R16-T8] a dry run's setup call carries --dry-run and there is no call without it"
H="$(make_home)"; CLOG="$H/cfab.log"; : > "$CLOG"
CFAB_LOG="$CLOG" wire_run "$H" --dry-run >/dev/null
[[ "$(setup_calls "$CLOG" | wc -l)" -ge 1 ]] && pass "at least one setup call" || fail "no setup call"
assert_eq "" "$(setup_calls "$CLOG" | grep -v -- '--dry-run')" "setup calls without --dry-run"

case_hdr "[R16-T9] a PRECONDITION_ERROR from setup stops the deploy with exit 1 and no Done block"
H="$(make_home)"
OUT="$(STUB_SETUP_OUT="$(error_envelope PRECONDITION_ERROR "legacy server running")" STUB_SETUP_RC=1 wire_run "$H" --yes)"; RC=$?
assert_eq 1 "$RC" "exit code"
[[ "$OUT" == *"legacy server running"* ]] && pass "showed setup's message" || fail "no setup message"
[[ "$OUT" != *"=== Done ==="* ]] && pass "no Done block" || fail "printed the Done block"

case_hdr "[R16-T10] UNKNOWN_VERB in a dry run prints the planned setup command and exits 0"
H="$(make_home)"
OUT="$(STUB_SETUP_OUT="$(error_envelope UNKNOWN_VERB "Unknown verb: 'setup'")" STUB_SETUP_RC=3 wire_run "$H" --dry-run)"; RC=$?
assert_eq 0 "$RC" "exit code"
grep -F 'cfab setup --payload' <<< "$OUT" | grep -qF -- '--components store,claude,sessions' && pass "showed the planned setup command" || fail "no planned setup command"
[[ "$OUT" == *"a real deploy installs the CLI first"* ]] && pass "said a real deploy installs the CLI first" || fail "no install note"

case_hdr "a dry run with an installed CLI that lacks a component prints the planned setup command and exits 0"
H="$(make_home)"
OLDER="$(error_envelope VALIDATION_ERROR "unknown component(s) sessions; choose from store, claude, codex, agy")"
OUT="$(STUB_SETUP_OUT="$OLDER" STUB_SETUP_RC=1 wire_run "$H" --dry-run)"; RC=$?
assert_eq 0 "$RC" "dry run exit code"
[[ "$OUT" == *"cfab setup --payload"* ]] && pass "showed the planned setup command" || fail "no planned setup command"
STUB_SETUP_OUT="$OLDER" STUB_SETUP_RC=1 wire_run "$H" --yes >/dev/null; RC=$?
assert_eq 1 "$RC" "deploy exit code"

case_hdr "[R16-T11] UNKNOWN_VERB in --check exits 1 with the cannot-check message"
H="$(make_home)"
OUT="$(STUB_SETUP_OUT="$(error_envelope UNKNOWN_VERB "Unknown verb: 'setup'")" STUB_SETUP_RC=3 wire_run "$H" --check)"; RC=$?
assert_eq 1 "$RC" "exit code"
[[ "$OUT" == *"cannot check"* ]] && pass "said it cannot check" || fail "no cannot-check message"

case_hdr "[R16-T12] an answer that is not a setup envelope is a failure with exit 1"
H="$(make_home)"
STUB_SETUP_OUT="cfab 0.9.0" wire_run "$H" --yes >/dev/null; RC=$?
assert_eq 1 "$RC" "exit code"

case_hdr "[R16-T13] an empty answer from setup is a failure with exit 1, never a pass"
H="$(make_home)"
STUB_SETUP_OUT="" wire_run "$H" --yes >/dev/null; RC=$?
assert_eq 1 "$RC" "deploy exit code"
STUB_SETUP_OUT="" wire_run "$H" --check >/dev/null; RC=$?
assert_eq 1 "$RC" "check exit code"

case_hdr "[R16-T14] --check with a current answer reports no drift and still runs the other checks"
H="$(make_home)"
OUT="$(wire_run "$H" --check)"; RC=$?
assert_eq 0 "$RC" "exit code"
[[ "$OUT" == *"No drift"* || "$OUT" == *"no drift"* ]] && pass "frozen-version check ran" || fail "no frozen-version check output"
[[ "$OUT" == *"journal mode"* || "$OUT" == *"journal_mode"* ]] && pass "journal-mode check ran" || fail "no journal-mode check output"
[[ "$OUT" == *"embedding model"* ]] && pass "model check ran" || fail "no model check output"

case_hdr "[R16-T15] --check with a drifted answer of two differences prints both and exits 3"
H="$(make_home)"
DRIFTED='{"ok": true, "verb": "setup", "data": {"state": "drifted", "differences": [{"component": "claude", "path": "/sandbox/.claude/agents/a.md", "kind": "modified"}, {"component": "store", "path": "/sandbox/_shared/guides/g.md", "kind": "missing"}]}}'
OUT="$(STUB_SETUP_OUT="$DRIFTED" wire_run "$H" --check)"; RC=$?
assert_eq 3 "$RC" "exit code"
assert_num 1 "$(grep -c 'agents/a.md' <<< "$OUT")" "lines naming agents/a.md"
assert_num 1 "$(grep -c 'guides/g.md' <<< "$OUT")" "lines naming guides/g.md"

case_hdr "[R16-T16] --check calls setup --check with the same payload and components"
H="$(make_home)"; CLOG="$H/cfab.log"; : > "$CLOG"
CFAB_LOG="$CLOG" wire_run "$H" --check --target both >/dev/null
CALL="$(setup_calls "$CLOG")"
[[ "$CALL" == *"--check"* && "$CALL" == *"--payload $DEPLOY_DIR "* && "$CALL" == *"--components store,claude,codex,sessions"* ]] \
  && pass "setup --check with payload and components" || fail "setup call: '$CALL'"

case_hdr "[R16-T17] --uninstall answered no exits 2 and makes no setup call"
H="$(make_home)"; CLOG="$H/cfab.log"; : > "$CLOG"
OUT="$(echo n | HOME="$H" CFAB_LOG="$CLOG" bash "$SCRIPT" --uninstall 2>&1)"; RC=$?
assert_eq 2 "$RC" "exit code"
assert_eq "" "$(setup_calls "$CLOG")" "setup calls"

case_hdr "[R16-T18] --uninstall --yes makes one setup --remove call and still prints the model line"
H="$(make_home)"; CLOG="$H/cfab.log"; : > "$CLOG"
OUT="$(CFAB_LOG="$CLOG" wire_run "$H" --uninstall --yes)"; RC=$?
assert_eq 0 "$RC" "exit code"
assert_num 1 "$(setup_calls "$CLOG" | wc -l)" "setup calls"
[[ "$(setup_calls "$CLOG")" == *"--remove"* ]] && pass "the call carries --remove" || fail "setup call: '$(setup_calls "$CLOG")'"
grep -F 'embedding model' <<< "$OUT" | grep -qF 'in place' && pass "model line printed" || fail "no model line"

case_hdr "[R16-T19] --uninstall --dry-run calls setup --remove --dry-run"
H="$(make_home)"; CLOG="$H/cfab.log"; : > "$CLOG"
CFAB_LOG="$CLOG" wire_run "$H" --uninstall --dry-run --yes >/dev/null
CALL="$(setup_calls "$CLOG")"
[[ "$CALL" == *"--remove"* && "$CALL" == *"--dry-run"* ]] && pass "remove and dry run" || fail "setup call: '$CALL'"

case_hdr "[R16-T28] --target codex finds the CLI in pipx's bin directory and pins setup to ~/.cfab"
H="$(make_home)"; CLOG="$H/cfab.log"; : > "$CLOG"
mkdir -p "$H/pipx-bin"
cat > "$H/pipx-bin/cfab" <<'PIPXCLI'
#!/usr/bin/env bash
echo "pipx-bin CFAB_DIR=${CFAB_DIR-unset} $*" >> "$CFAB_LOG"
echo '{"ok": true, "verb": "setup", "post_cascade": {"statuses": {"codex": "unchanged"}, "files_touched": []}}'
PIPXCLI
chmod +x "$H/pipx-bin/cfab"
OUT="$(CFAB_DIR="$H/elsewhere" STUB_PIPX_BIN_DIR="$H/pipx-bin" CFAB_LOG="$CLOG" wire_run "$H" --target codex --yes)"; RC=$?
assert_eq 0 "$RC" "exit code"
grep -qF "pipx-bin CFAB_DIR=$H/.cfab setup " "$CLOG" && pass "pipx-bin cfab ran setup on ~/.cfab" || fail "setup call: '$(cat "$CLOG")'"
assert_absent "$H/elsewhere"

case_hdr "[R16-T29] --uninstall exits 3 when setup kept edited files, and names them"
H="$(make_home)"
KEPT='{"ok": true, "verb": "setup", "post_cascade": {"statuses": {"codex": "removed", "record": "removed"}, "files_touched": [], "kept": ["/x/edited/SKILL.md"], "warnings": []}}'
OUT="$(STUB_SETUP_OUT="$KEPT" wire_run "$H" --target codex --uninstall --yes)"; RC=$?
assert_eq 3 "$RC" "exit code"
[[ "$OUT" == *"/x/edited/SKILL.md"* ]] && pass "named the kept file" || fail "kept file not shown"

case_hdr "[R16-T30] --uninstall --dry-run with kept files exits 0: nothing was removed"
H="$(make_home)"
OUT="$(STUB_SETUP_OUT="$KEPT" wire_run "$H" --target codex --uninstall --dry-run --yes)"; RC=$?
assert_eq 0 "$RC" "exit code"

case_hdr "[R16-T20] stage 1 makes no inject call, in a normal deploy and in a dry run"
H="$(make_home)"; LOG="$H/pipx.log"; : > "$LOG"
PIPX_LOG="$LOG" wire_run "$H" --yes >/dev/null
grep -q 'inject' "$LOG" && fail "pipx inject called" || pass "no inject call"
OUT="$(wire_run "$H" --dry-run)"
[[ "$OUT" != *"inject"* ]] && pass "dry run names no inject" || fail "dry run names an inject"

case_hdr "[R16-T21] pre-flight with no skill sources fails before any setup call"
FAKE="$(make_home)"
mkdir -p "$FAKE/cfab/deploy/claude-skills" "$FAKE/cfab/cfab-cli"
cp -f "$SCRIPT" "$FAKE/cfab/deploy/"
ln -s "$AGENTS_SRC" "$FAKE/cfab/deploy/claude-agents"
ln -s "$DEPLOY_DIR/cfab" "$FAKE/cfab/deploy/cfab"
H="$(make_home)"; CLOG="$H/cfab.log"; : > "$CLOG"
HOME="$H" CFAB_LOG="$CLOG" bash "$FAKE/cfab/deploy/$(basename "$SCRIPT")" --yes >/dev/null 2>&1; RC=$?
[[ "$RC" -ne 0 ]] && pass "non-zero exit ($RC)" || fail "exit 0 with no skills"
assert_eq "" "$(setup_calls "$CLOG")" "setup calls"

case_hdr "[R16-T22] a codex target whose adapter was skipped shows the reason and exits 0"
H="$(make_home)"
SKIPPED='{"ok": true, "verb": "setup", "post_cascade": {"statuses": {"store": "not_selected", "claude": "not_selected", "codex": "skipped", "record": "unchanged"}, "files_touched": [], "skipped": ["the Codex adapter: codex not found on PATH"], "warnings": [], "codex": {"status": "skipped", "reason": "codex not found on PATH"}}}'
OUT="$(STUB_SETUP_OUT="$SKIPPED" wire_run "$H" --target codex --yes)"; RC=$?
assert_eq 0 "$RC" "exit code"
[[ "$OUT" == *"codex not found on PATH"* ]] && pass "showed the reason" || fail "no skip reason"

case_hdr "[R16-T27] every case starts with the stub directory first on PATH"
assert_eq "$STUB_BIN/cfab" "$(command -v cfab)" "cfab on PATH"
assert_eq "$STUB_BIN/pipx" "$(command -v pipx)" "pipx on PATH"

case_hdr "[R16-T26] a real-verb case is skipped with a reason when the CLI test environment is missing"
OUT="$( CLI_VENV_PY=/nonexistent/cfab-cli/.venv/bin/python; FAIL=0; real_verb_guard; echo "rc=$? fail=$FAIL" )"
[[ "$OUT" == *"[skip]"*"CLI test environment missing at /nonexistent"* ]] && pass "skipped naming the missing environment" || fail "guard output: '$OUT'"
[[ "$OUT" == *"rc=1 fail=0"* ]] && pass "skipped, not failed" || fail "guard output: '$OUT'"

# Files under a home, as relative path and content; the record, DEPLOY.json and the
# registry's timestamps are blanked, and link texts lose the home's own path.
home_listing() {
  python3 - "$1" <<'PY'
import hashlib, json, os, sys
home = sys.argv[1]
for dirpath, dirnames, filenames in os.walk(home):
    dirnames.sort()
    for name in sorted(filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]):
        path = os.path.join(dirpath, name)
        rel = os.path.relpath(path, home)
        if rel.startswith("xdg/cfab/models") or name == ".branch-lock":
            continue
        if os.path.islink(path):
            print(rel, "->", os.readlink(path).replace(home, "~"))
        elif name in ("record.json", "DEPLOY.json"):
            print(rel, "(present)")
        elif name == "metadata.json":
            data = json.load(open(path))
            for b in data.get("branches", []):
                b["created_at"] = "*"
            print(rel, json.dumps(data, sort_keys=True))
        else:
            print(rel, hashlib.sha256(open(path, "rb").read().replace(home.encode(), b"~")).hexdigest())
PY
}

case_hdr "[R16-T23] with the real verb the script's deploy leaves the same files as a direct setup --payload"
H1=""
if real_verb_guard; then
  H1="$(make_home)"; H2="$(make_home)"
  [[ "$H1" != "$INVOKING_HOME" && "$H2" != "$INVOKING_HOME" ]] && pass "neither home is the invoking one" || fail "a home is the invoking one"
  HOME="$H1" CODEX_HOME="$H1/.codex" XDG_DATA_HOME="$H1/xdg" STUB_SETUP_REAL=1 bash "$SCRIPT" --yes >/dev/null 2>&1; RC=$?
  assert_eq 0 "$RC" "script deploy exit code"
  HOME="$H2" CODEX_HOME="$H2/.codex" XDG_DATA_HOME="$H2/xdg" env -u PYTHONPATH PYTHONUSERBASE="$CLI_USER_BASE" "$CLI_VENV_PY" -m cfab_cli.cli \
    setup --payload "$DEPLOY_DIR" --components store,claude,sessions >/dev/null 2>&1; RC=$?
  assert_eq 0 "$RC" "direct setup exit code"
  assert_eq "$(home_listing "$H2")" "$(home_listing "$H1")" "files under the two homes"
fi

case_hdr "[R5-T33] the session helper is placed with the targets claude, both and all, and not with codex"
if real_verb_guard; then
  for target in claude both all codex; do
    H="$(make_home)"
    HOME="$H" CODEX_HOME="$H/.codex" XDG_DATA_HOME="$H/xdg" STUB_SETUP_REAL=1 bash "$SCRIPT" --target "$target" --yes >/dev/null 2>&1
    if [[ "$target" == codex ]]; then assert_absent "$H/xdg/cfab/sessions"; else assert_present "$H/xdg/cfab/sessions/run.py"; fi
  done
fi

case_hdr "[R16-T24] with the real verb an uncommitted payload edit is deployed and marked dirty"
if real_verb_guard; then
  SRC="$(make_source_repo)"
  AGENT="$(ls "$SRC/claude-agents" | grep -v README | head -1)"
  echo "local edit" >> "$SRC/claude-agents/$AGENT"
  H="$(make_home)"
  CODEX_HOME="$H/.codex" deploy_from "$SRC" "$H" >/dev/null; RC=$?
  assert_eq 0 "$RC" "deploy exit code"
  assert_eq "$(sha256sum < "$SRC/claude-agents/$AGENT")" "$(sha256sum < "$H/.claude/agents/$AGENT")" "deployed agent"
  assert_eq "true" "$(python3 -c 'import json,sys; print(str(json.load(open(sys.argv[1]))["payload"]["dirty"]).lower())' "$H/.cfab-branches/_setup/record.json")" "record dirty"
  assert_eq "true" "$(python3 -c 'import json,sys; print(str(json.load(open(sys.argv[1]))["dirty"]).lower())' "$H/.cfab-branches/_shared/templates/factory/DEPLOY.json")" "DEPLOY.json dirty"
fi

case_hdr "[R16-T25] with the real verb a second deploy changes nothing, --check exits 0, --uninstall leaves no deployed file"
if [[ -z "$H1" ]]; then
  skip "needs the home of [R16-T23]"
else
  stamp_listing() { find "$1" -path "$1/xdg" -prune -o \( -type f ! -name .branch-lock \) -printf '%P %T@\n' | sort; }
  BEFORE="$(stamp_listing "$H1")"
  HOME="$H1" CODEX_HOME="$H1/.codex" XDG_DATA_HOME="$H1/xdg" STUB_SETUP_REAL=1 bash "$SCRIPT" --yes >/dev/null 2>&1
  assert_eq "$BEFORE" "$(stamp_listing "$H1")" "deployed files after a second deploy"
  HOME="$H1" CODEX_HOME="$H1/.codex" XDG_DATA_HOME="$H1/xdg" STUB_SETUP_REAL=1 bash "$SCRIPT" --check >/dev/null 2>&1; RC=$?
  assert_eq 0 "$RC" "check exit code"
  RECORDED="$(python3 -c 'import json,sys; print("\n".join(f["dest"] for f in json.load(open(sys.argv[1]))["files"]))' "$H1/.cfab-branches/_setup/record.json")"
  HOME="$H1" CODEX_HOME="$H1/.codex" XDG_DATA_HOME="$H1/xdg" STUB_SETUP_REAL=1 bash "$SCRIPT" --uninstall --yes >/dev/null 2>&1
  LEFT=0
  while IFS= read -r dest; do [[ -n "$dest" && -e "$dest" ]] && LEFT=$((LEFT + 1)); done <<< "$RECORDED"
  assert_num 0 "$LEFT" "recorded files left after uninstall"
fi


# ---------------------------------------------------------------------------

echo
echo "=== $PASS passed, $FAIL failed, $SKIP skipped ==="
[[ $FAIL -eq 0 ]]
