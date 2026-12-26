#!/usr/bin/env bash
# deploy-cfab-agents.sh
#
# One orchestrated, idempotent, branch-aware installer for CFAB Phase 1.
# This is the ONLY script that modifies files outside the project source tree.
#
# It replaces the four disjoint installers (this script's old copy-only mode +
# a manual `cp -r` of the scaffold + three manual `pipx install`s + a manual
# `claude mcp add`) with a single five-stage orchestrator:
#
#   Stage 0  Pre-flight        — verify tooling, resolve the ~/.cfab symlink,
#                                detect a running cfab-mcp process.
#   Stage 1  Install binary    — pipx install the `cfab` CLI, place the embedding
#                                model with `cfab model fetch`, and set
#                                knowledge.db to WAL (fixes the MCP/UI write stall).
#   Stages 2-4  cfab setup    — remove the three retired command files, then
#                                one setup call with this checkout as the payload:
#                                creates or migrates the store's branch layout,
#                                places the shared assets, DEPLOY.json and the
#                                model tiers, the agents and skills, and (for the
#                                codex target) the Codex adapter, and writes the
#                                deployment record.
#   Stage 5  MCP deregistration  — LAST, fired once, gated on a clean agent tree:
#                                 remove all three cfab-mcp registrations
#                                 (keeping the binary).
#
# Modes:
#   ./deploy-cfab-agents.sh              # Interactive: run all five stages
#   ./deploy-cfab-agents.sh --yes        # Run all five stages, no prompt
#   ./deploy-cfab-agents.sh --dry-run    # Preview every stage; mutate nothing
#   ./deploy-cfab-agents.sh --check      # Report drift (cfab setup --check)
#   ./deploy-cfab-agents.sh --uninstall  # cfab setup --remove (edited files are
#                                          #   backed up in the setup folder)
#
# Exit codes:
#   0 - Success (or --check found no drift)
#   1 - Pre-flight failure (missing tooling / source trees)
#   2 - User cancelled
#   3 - --check detected drift (diagnostic signal; nothing was mutated)
#
# Binding decisions honored (see the deploy-mcp-disposition RD):
#   * Deregister != uninstall — the cfab-mcp binary stays installed.
#   * Per-branch knowledge/ and planning/ are sacrosanct — never clobbered.
#   * All JSON edits use python3 (json-aware), never sed, and tolerate
#     already-absent blocks so re-runs are idempotent.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# The project's cfab/ dir is the parent of deploy/ — CLI + MCP packages live there.
CFAB_PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# --- Source locations ---
AGENTS_DIR="$SCRIPT_DIR/claude-agents"
SKILLS_DIR="$SCRIPT_DIR/claude-skills"                  # skills PARENT — one subdir per skill
SCAFFOLD_SRC="$SCRIPT_DIR/cfab"                       # templates/, guides/, scripts/, CLAUDE.md, ...
CLI_PKG_DIR="$CFAB_PROJECT_DIR/cfab-cli"            # the `cfab` binary package
MCP_PKG_DIR="$CFAB_PROJECT_DIR/knowledge-mcp"         # reference only (never installed/removed here)

# --- Deploy targets ---
DEPLOY_COMMANDS="$HOME/.claude/commands"   # no longer written; still swept for retired commands
DEPLOY_AGENTS="$HOME/.claude/agents"
# SHARED parent — may also hold unrelated skills. Skills
# install to $DEPLOY_SKILLS/<name>/SKILL.md; this directory is never ours to remove.
DEPLOY_SKILLS="$HOME/.claude/skills"

# --- Branch/symlink layout (contract mirrored from cfab_branch/config.py) ---
CFAB_SYMLINK="$HOME/.cfab"
BRANCHES_ROOT="$HOME/.cfab-branches"
SHARED_DIR="$BRANCHES_ROOT/_shared"

# --- Runtime config edited at deploy time ---
CLAUDE_JSON="$HOME/.claude.json"                        # locations A (user) + B (project dup)
SETTINGS_JSON="$HOME/.claude/settings.json"            # location C (stale cfab-knowledge)

# --- Install constants ---
EMBED_MODEL="all-MiniLM-L6-v2"
# Distribution names; their site-packages directories use underscores.
TORCH_STACK_PKGS=("torch" "sentence-transformers")

# --- Excludes / historical cleanup ---
EXCLUDE_FILES=("README.md")
# Old command files to remove from the deployed location (grown retirement list).
OLD_COMMANDS=(
  "cfab-index.md"
  "cfab-systems.md"
  "cfab-integrations.md"
)

# ============================================================================
# Argument parsing
# ============================================================================

MODE="deploy"          # deploy | check | uninstall
DRY_RUN=false
AUTO_YES=false
TARGET="claude"        # preserve the existing installer default
CLIENT_ARGS=()

while [[ $# -gt 0 ]]; do
  arg="$1"
  case "$arg" in
    --target)
      [[ $# -ge 2 ]] || { echo "--target requires claude, codex, agy, both, or all" >&2; exit 1; }
      TARGET="$2"
      shift
      ;;
    --target=*)  TARGET="${arg#--target=}" ;;
    --dry-run)   DRY_RUN=true; CLIENT_ARGS+=("$arg") ;;
    --yes)       AUTO_YES=true; CLIENT_ARGS+=("$arg") ;;
    --check)     MODE="check"; CLIENT_ARGS+=("$arg") ;;
    --uninstall) MODE="uninstall"; CLIENT_ARGS+=("$arg") ;;
    -h|--help)
      cat <<'EOF'
Usage: deploy-cfab-agents.sh [--target claude|codex|agy|both|all] [MODE] [--dry-run] [--yes]

Modes:
  (default)     Run all five deploy stages.
  --check       Report drift between source and deployed state; mutate nothing.
  --uninstall   Remove what cfab setup recorded (cfab setup --remove);
                edited files are backed up first; never delete live data.

Options:
  --target      Client to deploy/check/uninstall (default: claude).
                codex / agy runs only that adapter's setup component, with the installed CLI
                and store; a missing client binary is reported and exits 0.
                both deploys Claude assets and Codex; all deploys Claude, Codex, and agy.
  --dry-run     Print every planned operation; mutate nothing.
  --yes         Skip the confirmation prompt.
  -h, --help    Show this help.

Exit codes: 0 success | 1 pre-flight failure | 2 cancelled | 3 drift (--check).
EOF
      exit 0
      ;;
    *)
      echo "Unknown argument: $arg" >&2
      echo "Try: $0 --help" >&2
      exit 1
      ;;
  esac
  shift
done

# The components cfab setup acts on, for every mode.
ADAPTER_ONLY=false
case "$TARGET" in
  claude) COMPONENTS="store,claude,sessions" ;;
  codex)  COMPONENTS="codex"; ADAPTER_ONLY=true ;;
  agy)    COMPONENTS="agy"; ADAPTER_ONLY=true ;;
  both)   COMPONENTS="store,claude,codex,sessions" ;;
  all)    COMPONENTS="store,claude,codex,agy,sessions" ;;
  *) echo "Unknown target: $TARGET (expected claude, codex, agy, both, or all)" >&2; exit 1 ;;
esac

# ============================================================================
# Output + dry-run helpers
# ============================================================================

ACTION_COUNT=0

c_hdr()  { echo; echo "=== $* ==="; }
c_info() { echo "  $*"; }
c_ok()   { echo "  [ok] $*"; }
c_warn() { echo "  [warn] $*" >&2; }
c_err()  { echo "  [ERROR] $*" >&2; }

# Print (and count) an action; prefix with [DRY RUN] when previewing.
run_action() {
  local prefix=""
  $DRY_RUN && prefix="[DRY RUN] "
  echo "  ${prefix}$*"
  ACTION_COUNT=$((ACTION_COUNT + 1))
}

is_excluded() {
  local name="$1"
  local excluded
  for excluded in "${EXCLUDE_FILES[@]}"; do
    [[ "$name" == "$excluded" ]] && return 0
  done
  return 1
}

# ============================================================================
# JSON surgery (python3 only — never sed). All helpers tolerate absent files
# and absent keys so re-runs are idempotent.
# ============================================================================

# json_delete_path <file> <dotted.path.to.delete>
# Deletes a nested key if present. Supports literal "/home/alice"-style segments
# via the JSON-encoded key list passed as remaining args.
json_delete_key() {
  local file="$1"; shift
  [[ -f "$file" ]] || { c_info "skip (absent): $file"; return 0; }
  python3 - "$file" "$@" <<'PY'
import json, sys
path = sys.argv[1]
keys = sys.argv[2:]
try:
    with open(path) as fh:
        data = json.load(fh)
except Exception as ex:
    print(f"  [warn] could not parse {path}: {ex}", file=sys.stderr)
    sys.exit(0)

node = data
for k in keys[:-1]:
    if not isinstance(node, dict) or k not in node:
        node = None
        break
    node = node[k]

removed = False
if isinstance(node, dict) and keys[-1] in node:
    del node[keys[-1]]
    removed = True

if removed:
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=2)
    import os
    os.replace(tmp, path)
    print(f"  [ok] removed key path: {' -> '.join(keys)}")
else:
    print(f"  [ok] key path already absent: {' -> '.join(keys)}")

# Verify the file still parses (safety on live config).
with open(path) as fh:
    json.load(fh)
PY
}

# json_has_key <file> <keys...>  -> prints "yes"/"no"
json_has_key() {
  local file="$1"; shift
  [[ -f "$file" ]] || { echo "no"; return 0; }
  python3 - "$file" "$@" <<'PY'
import json, sys
path = sys.argv[1]; keys = sys.argv[2:]
try:
    data = json.load(open(path))
except Exception:
    print("no"); sys.exit(0)
node = data
for k in keys:
    if not isinstance(node, dict) or k not in node:
        print("no"); sys.exit(0)
    node = node[k]
print("yes")
PY
}

backup_file() {
  # Timestamped backup of a file before we mutate it. No-op in dry-run.
  local file="$1"
  [[ -f "$file" ]] || return 0
  local ts stamp
  ts="$(date -u +%Y%m%d-%H%M%S)"
  stamp="${file}.${ts}.bak"
  if $DRY_RUN; then
    run_action "Backup $file -> $stamp"
  else
    cp -f "$file" "$stamp"
    c_ok "backed up $file -> $stamp"
  fi
}

# ============================================================================
# Symlink resolution + MCP process detection (Stage 0 building blocks)
# ============================================================================

RESOLVED_CFAB=""   # real dir behind ~/.cfab
RESOLVED_SHARED=""   # _shared/ invariant target

resolve_symlinks() {
  # Resolve ~/.cfab explicitly (readlink), never follow blindly.
  if [[ -L "$CFAB_SYMLINK" ]]; then
    RESOLVED_CFAB="$(readlink -f "$CFAB_SYMLINK")"
  elif [[ -d "$CFAB_SYMLINK" ]]; then
    RESOLVED_CFAB="$CFAB_SYMLINK"   # not a symlink (unusual) but usable
  else
    RESOLVED_CFAB=""
  fi
  if [[ -d "$SHARED_DIR" ]]; then
    RESOLVED_SHARED="$SHARED_DIR"
  else
    RESOLVED_SHARED=""
  fi
}

# Mirror cfab_branch.mcp_notify.find_mcp_processes() in shell: scan
# /proc/<pid>/cmdline for cfab-mcp / cfab_mcp. Prints matching PIDs.
find_mcp_processes() {
  local pid cmdline
  [[ -d /proc ]] || return 0
  for pid_dir in /proc/[0-9]*; do
    pid="${pid_dir#/proc/}"
    [[ "$pid" == "$$" ]] && continue
    [[ -r "$pid_dir/cmdline" ]] || continue
    cmdline="$(tr '\0' ' ' < "$pid_dir/cmdline" 2>/dev/null || true)"
    if [[ "$cmdline" == *cfab-mcp* || "$cmdline" == *cfab_mcp* ]]; then
      echo "$pid"
    fi
  done
}

# ============================================================================
# Discovery
# ============================================================================

discover_sources() {
  SKILLS=()
  AGENTS=()
  local d f name
  # A skill is any subdir carrying a SKILL.md — the subdir NAME is the /command,
  # so it is copied through untouched. A loose README.md here is not a skill.
  for d in "$SKILLS_DIR"/*/; do
    [[ -f "$d/SKILL.md" ]] || continue
    name="$(basename "$d")"
    SKILLS+=("$name")
  done
  for f in "$AGENTS_DIR"/*.md; do
    [[ -f "$f" ]] || continue
    name="$(basename "$f")"
    is_excluded "$name" && continue
    AGENTS+=("$name")
  done
}

source_git_sha() {
  git -C "$SCRIPT_DIR" rev-parse --short HEAD 2>/dev/null || echo "unknown"
}

current_branch_name() {
  # The active cfab branch = basename of the resolved ~/.cfab target.
  if [[ -n "$RESOLVED_CFAB" ]]; then
    basename "$RESOLVED_CFAB"
  else
    echo "unknown"
  fi
}

# ============================================================================
# STAGE 0 — Pre-flight
# ============================================================================

MCP_RUNNING_PIDS=""

stage0_preflight() {
  c_hdr "Stage 0 — Pre-flight"

  local missing=0
  for tool in pipx claude python3; do
    if command -v "$tool" >/dev/null 2>&1; then
      c_ok "found: $tool"
    else
      c_err "missing required tool: $tool"
      missing=1
    fi
  done

  for d in "$SKILLS_DIR" "$AGENTS_DIR" "$SCAFFOLD_SRC"; do
    if [[ -d "$d" ]]; then
      c_ok "source present: $d"
    else
      c_err "source tree missing: $d"
      missing=1
    fi
  done
  if [[ -d "$CLI_PKG_DIR" ]]; then
    c_ok "cfab-cli package present: $CLI_PKG_DIR"
  else
    c_err "cfab-cli package missing: $CLI_PKG_DIR"
    missing=1
  fi

  # Skills are the only delivery vehicle for /cfab-*, so discovering none means a
  # broken checkout; it fails here, before stage 1 or setup changes anything.
  if [[ -d "$SKILLS_DIR" ]]; then
    discover_sources
    if [[ ${#SKILLS[@]} -eq 0 ]]; then
      c_err "no skills discovered under $SKILLS_DIR (expected one subdir per skill, each with a SKILL.md)"
      missing=1
    else
      c_ok "${#SKILLS[@]} skill source(s) discovered"
    fi
  fi

  if [[ $missing -ne 0 ]]; then
    c_err "pre-flight failed"
    exit 1
  fi

  resolve_symlinks
  if [[ -n "$RESOLVED_CFAB" ]]; then
    c_ok "~/.cfab -> $RESOLVED_CFAB (branch: $(current_branch_name))"
  else
    c_info "~/.cfab does not resolve to a directory yet — cfab setup creates the branch layout"
  fi
  if [[ -n "$RESOLVED_SHARED" ]]; then
    c_ok "_shared/ invariant target: $RESOLVED_SHARED"
  else
    c_info "_shared/ ($SHARED_DIR) not found — cfab setup creates it, or migrates a plain store"
  fi

  MCP_RUNNING_PIDS="$(find_mcp_processes | tr '\n' ' ' | sed 's/ *$//')"
  if [[ -n "$MCP_RUNNING_PIDS" ]]; then
    c_warn "cfab-mcp process(es) running: PID(s) $MCP_RUNNING_PIDS"
    c_warn "  (cfab setup refuses to migrate a plain store while one is live;"
    c_warn "   this deploy never restarts the process)"
  else
    c_ok "no running cfab-mcp process detected"
  fi
}

# ============================================================================
# STAGE 1 — Install the cfab binary (CLI + embedding model + WAL)
# ============================================================================

# A forced install reuses the existing environment, so the old torch stack is shed first.
stage1_install_binary() {
  c_hdr "Stage 1 — Install cfab binary"

  stage1_shed_torch_env

  if $DRY_RUN; then
    run_action "pipx install --force '${CLI_PKG_DIR}'"
  else
    c_info "installing cfab-cli (this can take a minute)..."
    pipx install --force "${CLI_PKG_DIR}"
    c_ok "cfab installed"
  fi

  stage1_shed_legacy_indexer

  stage1_fetch_model

  # Set knowledge.db to WAL so migrated CLI writes don't block on the retained
  # MCP/UI holding the DB (audit finding N1). Idempotent; tolerates absent DB.
  stage1_set_wal
}

pipx_venvs_root() {
  pipx environment --value PIPX_LOCAL_VENVS 2>/dev/null || echo "$HOME/.local/pipx/venvs"
}

# The CLI stage 1 installed: pipx's bin directory first, then whatever is on PATH.
resolve_cfab_cli() {
  local bin_dir
  bin_dir="$(pipx environment --value PIPX_BIN_DIR 2>/dev/null || true)"
  [[ -n "$bin_dir" ]] || bin_dir="$HOME/.local/bin"
  if [[ -x "$bin_dir/cfab" ]]; then
    echo "$bin_dir/cfab"
    return 0
  fi
  command -v cfab 2>/dev/null || return 1
}

stage1_shed_torch_env() {
  local site pkg found=""
  for site in "$(pipx_venvs_root)"/cfab-cli/lib/python*/site-packages; do
    for pkg in "${TORCH_STACK_PKGS[@]}"; do
      [[ -d "$site/${pkg//-/_}" ]] && found="$site/${pkg//-/_}"
    done
  done
  [[ -n "$found" ]] || return 0
  if $DRY_RUN; then
    run_action "pipx uninstall cfab-cli  (its environment still holds $found)"
    return 0
  fi
  c_info "removing the cfab-cli environment once: it still holds $found"
  if pipx uninstall cfab-cli; then
    c_ok "old cfab-cli environment removed"
  else
    c_warn "pipx uninstall cfab-cli failed; installing over the existing environment"
  fi
}

# A manual pipx install was the only way the retired indexer reached a machine.
stage1_shed_legacy_indexer() {
  [[ -d "$(pipx_venvs_root)/cfab-index" ]] || return 0
  if $DRY_RUN; then
    run_action "pipx uninstall cfab-index  (the retired legacy indexer)"
    return 0
  fi
  c_info "removing the retired legacy indexer (cfab-index)"
  if pipx uninstall cfab-index; then
    c_ok "legacy cfab-index removed"
  else
    c_warn "pipx uninstall cfab-index failed; remove it by hand with 'pipx uninstall cfab-index'"
  fi
}

stage1_fetch_model() {
  if $DRY_RUN; then
    run_action "cfab model fetch  (place the embedding model '$EMBED_MODEL' at its pinned revision)"
    return 0
  fi
  local cli out rc=0 summary
  cli="$(resolve_cfab_cli)" || cli=""
  if [[ -z "$cli" ]]; then
    c_warn "no cfab CLI found to run 'cfab model fetch'; semantic search degrades to keyword until it succeeds"
    return 0
  fi
  c_info "placing the embedding model '$EMBED_MODEL' with 'cfab model fetch'..."
  out="$("$cli" model fetch)" || rc=$?
  if [[ "$rc" -ne 0 ]]; then
    c_warn "'cfab model fetch' failed (exit $rc); semantic search degrades to keyword until it succeeds"
    return 0
  fi
  summary="$(python3 -c '
import json, sys
try:
    pc = json.loads(sys.stdin.read())["post_cascade"]
    print(str(pc["action"]) + ": " + str(pc["path"]))
except Exception:
    pass
' <<< "$out" 2>/dev/null || true)"
  if [[ -n "$summary" ]]; then
    c_ok "embedding model $summary"
  else
    c_ok "'cfab model fetch' finished"
  fi
}

# Prints ok, missing, unverified or unknown, then the source and path when known.
model_status_verdict() {
  python3 -c '
import json, sys
try:
    d = json.loads(sys.stdin.read())["data"]
    available, verified = d["available"], d["verified"]
except Exception:
    print("unknown")
    sys.exit(0)
where = str(d.get("source")) + " " + str(d.get("path"))
if not available:
    print("missing")
elif verified is True:
    print("ok " + where)
else:
    print("unverified " + where)
'
}

# A bare fetch writes the per-user copy, so any other resolved copy needs --dest to be repaired.
model_remedy() {
  local verdict="$1" source path
  if [[ "$verdict" == missing ]]; then
    if [[ -n "${CFAB_MODEL_DIR:-}" ]]; then
      echo "'cfab model fetch --dest $CFAB_MODEL_DIR', or unset CFAB_MODEL_DIR"
    else
      echo "'cfab model fetch'"
    fi
    return 0
  fi
  read -r _ source path <<< "$verdict"
  if [[ "$source" == user || -z "$path" || "$path" == None ]]; then
    echo "'cfab model fetch --force'"
  else
    echo "'cfab model fetch --force --dest $path'"
  fi
}

# Returns 1 only for real drift; an unreachable CLI or an unexpected answer is skipped.
check_model() {
  local cli out verdict
  cli="$(resolve_cfab_cli)" || cli=""
  if [[ -z "$cli" ]]; then
    c_info "embedding model: state unknown (no cfab CLI found); skipped"
    return 0
  fi
  out="$("$cli" model status --verify 2>/dev/null)" || true
  verdict="$(model_status_verdict <<< "$out")"
  case "$verdict" in
    ok*)        c_ok "embedding model $EMBED_MODEL available and verified (source: ${verdict#ok })" ;;
    missing)    c_info "DRIFT  embedding model $EMBED_MODEL not installed (run $(model_remedy missing))"; return 1 ;;
    unverified*) c_info "DRIFT  embedding model $EMBED_MODEL failed verification (source: ${verdict#unverified }; run $(model_remedy "$verdict"))"; return 1 ;;
    *)          c_info "embedding model: state unknown ('cfab model status --verify' gave no envelope); skipped" ;;
  esac
  return 0
}

stage1_set_wal() {
  local db="${RESOLVED_CFAB:-$CFAB_SYMLINK}/knowledge.db"
  if [[ ! -f "$db" ]]; then
    c_info "no knowledge.db yet ($db) — WAL is set on first 'cfab rebuild'"
    return 0
  fi
  if $DRY_RUN; then
    run_action "Set PRAGMA journal_mode=WAL on $db"
    return 0
  fi
  local mode
  mode="$(python3 - "$db" <<'PY'
import sqlite3, sys
db = sys.argv[1]
con = sqlite3.connect(db)
try:
    print(con.execute("PRAGMA journal_mode=WAL").fetchone()[0])
finally:
    con.close()
PY
)"
  if [[ "$mode" == "wal" ]]; then
    c_ok "knowledge.db journal_mode=WAL"
  else
    c_warn "knowledge.db journal_mode is '$mode' (expected wal) — a live holder may block the switch"
  fi
}

# Setup places no command files, so the three retired ones are removed here, in the setup step.
retire_commands() {
  local name found=0
  for name in "${OLD_COMMANDS[@]}"; do
    if [[ -f "$DEPLOY_COMMANDS/$name" ]]; then
      found=1
      if $DRY_RUN; then
        run_action "Remove legacy $DEPLOY_COMMANDS/$name"
      else
        rm -f "$DEPLOY_COMMANDS/$name"
        c_ok "removed legacy $name"
      fi
    fi
  done
  [[ "$found" -eq 1 ]] || c_info "no legacy command files present"
}

SETUP_ERR=""

setup_command() {
  # setup_command <extra args...>  -> the setup invocation, one word per line
  printf '%s\n' setup --payload "$SCRIPT_DIR" --components "$COMPONENTS" "$@"
}

# Reads a setup envelope on stdin; prints its verdict, then one line per detail.
setup_verdict() {
  python3 -c '
import json, sys
text = sys.stdin.read()
try:
    doc = json.loads(text)
except ValueError:
    print("invalid")
    sys.exit(0)
if not isinstance(doc, dict) or doc.get("verb") != "setup" and "error" not in doc:
    print("invalid")
    sys.exit(0)
if doc.get("ok") is False:
    err = doc.get("error") or {}
    print("error " + str(err.get("code")))
    print(str(err.get("message", "")))
    sys.exit(0)
body = doc.get("data") or doc.get("post_cascade")
if not isinstance(body, dict):
    print("invalid")
    sys.exit(0)
if "state" in body:
    print("state " + str(body["state"]))
    for diff in body.get("differences") or []:
        print("DRIFT  " + str(diff.get("kind")) + "  " + str(diff.get("path")))
    sys.exit(0)
print("ok")
statuses = body.get("statuses") or {}
print("statuses: " + ", ".join(k + "=" + str(v) for k, v in statuses.items()))
for name in ("codex", "agy"):
    adapter = body.get(name) or {}
    if isinstance(adapter, dict) and adapter.get("status") == "skipped" and adapter.get("reason"):
        print(name + " skipped: " + str(adapter["reason"]))
for line in body.get("skipped") or []:
    print("skipped: " + str(line))
for line in body.get("warnings") or []:
    print("warning: " + str(line))
for line in body.get("kept") or []:
    print("kept: " + str(line))
'
}

# Runs one setup call. Sets SETUP_OUT and SETUP_RC; never trips set -e.
run_setup() {
  local cli
  cli="$(resolve_cfab_cli)" || cli=""
  SETUP_OUT=""; SETUP_RC=0
  if [[ -z "$cli" ]]; then
    SETUP_RC=127
    return 0
  fi
  [[ -n "$SETUP_ERR" ]] || { SETUP_ERR="$(mktemp)"; trap 'rm -f "$SETUP_ERR"' EXIT; }
  local args=()
  mapfile -t args < <(setup_command "$@")
  # Every other step of this script acts on ~/.cfab, so setup must too, whatever CFAB_DIR the shell exports.
  SETUP_OUT="$(CFAB_DIR="$CFAB_SYMLINK" "$cli" "${args[@]}" 2>"$SETUP_ERR")" || SETUP_RC=$?
  [[ -s "$SETUP_ERR" ]] && sed 's/^/  /' "$SETUP_ERR"
  return 0
}

planned_setup_line() {
  echo "cfab $(setup_command "$@" | tr '\n' ' ' | sed 's/ $//')"
}

stage_setup() {
  c_hdr "Stages 2-4 — cfab setup (components: $COMPONENTS)"
  $ADAPTER_ONLY || retire_commands
  local extra=() verdict
  $DRY_RUN && extra+=(--dry-run)
  run_setup "${extra[@]}"
  verdict="$(setup_verdict <<< "$SETUP_OUT")"
  case "$verdict" in
    ok*)
      sed -n '2,$p' <<< "$verdict" | sed 's/^/  /'
      c_ok "cfab setup finished"
      ;;
    "error UNKNOWN_VERB"*)
      if $DRY_RUN; then
        run_action "$(planned_setup_line "${extra[@]}")"
        c_info "the installed cfab does not know 'setup' yet; a real deploy installs the CLI first"
      else
        c_err "the installed cfab does not know 'setup'; the install in stage 1 did not take"
        exit 1
      fi
      ;;
    "error VALIDATION_ERROR"*"unknown component"*)
      if ! $DRY_RUN; then
        c_err "cfab setup refused or failed: $(sed -n '2p' <<< "$verdict")"
        exit 1
      fi
      run_action "$(planned_setup_line "${extra[@]}")"
      c_info "the installed cfab does not know every component yet; a real deploy installs the CLI first"
      ;;
    error*)
      c_err "cfab setup refused or failed: $(sed -n '2p' <<< "$verdict")"
      exit 1
      ;;
    *)
      if [[ "$SETUP_RC" -eq 127 ]] && $DRY_RUN; then
        run_action "$(planned_setup_line "${extra[@]}")"
        c_info "no cfab CLI found; a real deploy installs the CLI first"
        return 0
      fi
      c_err "cfab setup gave no setup envelope (exit $SETUP_RC)"
      exit 1
      ;;
  esac
}


# ============================================================================
# STAGE 5 — MCP deregistration (LAST, fired once, gated)
# ============================================================================

stage5_gate_clean() {
  # Returns 0 (clean) when no deployed agent/command/skill references the MCP.
  local hits
  hits="$(grep -rl "mcp__cfab-mcp__" "$DEPLOY_AGENTS" "$DEPLOY_COMMANDS" "$DEPLOY_SKILLS" 2>/dev/null || true)"
  if [[ -n "$hits" ]]; then
    STAGE5_BLOCKERS="$hits"
    return 1
  fi
  STAGE5_BLOCKERS=""
  return 0
}

stage5_deregister_mcp() {
  c_hdr "Stage 5 — MCP deregistration (gated cutover)"

  if ! stage5_gate_clean; then
    local n
    n="$(printf '%s\n' "$STAGE5_BLOCKERS" | grep -c . || true)"
    c_warn "gate NOT clean: $n deployed file(s) still reference mcp__cfab-mcp__:"
    printf '%s\n' "$STAGE5_BLOCKERS" | sed 's/^/      /'
    c_warn "skipping Stage 5 (this is expected until skill-agent-migration's agents are deployed)"
    return 0
  fi
  c_ok "gate clean — no deployed agent references mcp__cfab-mcp__"

  # Back up the two live config files before any edit.
  backup_file "$CLAUDE_JSON"
  backup_file "$SETTINGS_JSON"

  if $DRY_RUN; then
    run_action "claude mcp remove cfab-mcp -s user            (location A)"
    run_action "delete .mcpServers['cfab-mcp'] in ~/.claude.json  (location A, sweep)"
    run_action "delete .projects['$HOME'].mcpServers['cfab-mcp'] in ~/.claude.json  (location B)"
    run_action "delete .mcpServers['cfab-knowledge'] in settings.json  (location C, stale key)"
    c_info "cfab-mcp BINARY is kept installed (deregister != uninstall)"
    return 0
  fi

  # (A) user-scope, via the claude CLI (keeps claude's own bookkeeping tidy),
  # then a JSON sweep in case the CLI is unavailable or already-clean.
  if command -v claude >/dev/null 2>&1; then
    claude mcp remove cfab-mcp -s user >/dev/null 2>&1 || true
  fi
  json_delete_key "$CLAUDE_JSON" mcpServers cfab-mcp

  # (B) the projects["$HOME"] duplicate — direct JSON edit (robust vs cwd).
  json_delete_key "$CLAUDE_JSON" projects "$HOME" mcpServers cfab-mcp

  # (C) the STALE, differently-keyed block the claude CLI cannot see.
  json_delete_key "$SETTINGS_JSON" mcpServers cfab-knowledge

  c_ok "cfab-mcp deregistered from all three locations; binary left installed"
}

# ============================================================================
# --check : drift detection (read-only)
# ============================================================================

mode_check() {
  c_hdr "Drift check (read-only)"
  $ADAPTER_ONLY || resolve_symlinks
  local drift=0 verdict
  run_setup --check
  verdict="$(setup_verdict <<< "$SETUP_OUT")"
  case "$verdict" in
    "state current"*) c_ok "deployed assets match the record and the payload" ;;
    state*)
      sed -n '2,$p' <<< "$verdict" | sed 's/^/  /'
      c_info "DRIFT  setup reports ${verdict%%$'\n'*}"
      drift=$((drift + 1))
      ;;
    "error UNKNOWN_VERB"*)
      c_err "cannot check: the installed cfab does not know 'setup' yet; a real deploy installs the CLI first"
      exit 1
      ;;
    *)
      c_err "cannot check: 'cfab setup --check' gave no usable answer (exit $SETUP_RC)"
      exit 1
      ;;
  esac

  if ! $ADAPTER_ONLY; then
    local db="${RESOLVED_CFAB:-$CFAB_SYMLINK}/knowledge.db"
    if [[ -f "$db" ]]; then
      local jm
      jm="$(python3 -c "import sqlite3,sys;print(sqlite3.connect(sys.argv[1]).execute('PRAGMA journal_mode').fetchone()[0])" "$db" 2>/dev/null || echo "?")"
      [[ "$jm" == "wal" ]] && c_ok "knowledge.db journal_mode=wal" || { c_info "DRIFT  knowledge.db journal_mode=$jm (expected wal)"; drift=$((drift + 1)); }
    else
      c_info "journal mode: no knowledge.db yet"
    fi

    check_model || drift=$((drift + 1))
  fi

  echo
  if [[ "${drift:-0}" -gt 0 ]]; then
    c_warn "drift detected ($drift item(s)); nothing was modified"
    exit 3
  fi
  c_ok "no drift — deployed state matches source"
  exit 0
}

# ============================================================================
# --uninstall : cfab setup --remove (backups go to the setup folder;
#               branch data, the layout and the CLI are never removed)
# ============================================================================

mode_uninstall() {
  c_hdr "Uninstall (cfab setup --remove; branch data is never touched)"
  if ! $AUTO_YES && ! $DRY_RUN; then
    echo -n "Remove the deployed agents, skills and shared assets (live knowledge/planning are NEVER touched)? [y/N] "
    read -r resp
    [[ "$resp" =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 2; }
  fi

  c_info "not re-registering the MCP (R4.3: no registration survives Phase 1)"

  local extra=(--remove) verdict
  $DRY_RUN && extra+=(--dry-run)
  run_setup "${extra[@]}"
  verdict="$(setup_verdict <<< "$SETUP_OUT")"
  local kept=0
  case "$verdict" in
    ok*)
      sed -n '2,$p' <<< "$verdict" | sed 's/^/  /'
      kept="$(grep -c '^kept: ' <<< "$verdict" || true)"
      ;;
    "error UNKNOWN_VERB"*)
      if $DRY_RUN; then
        run_action "$(planned_setup_line "${extra[@]}")"
        c_info "the installed cfab does not know 'setup' yet; a real deploy installs the CLI first"
      else
        c_err "the installed cfab does not know 'setup'; deploy first, then uninstall"
        exit 1
      fi
      ;;
    error*)
      c_err "cfab setup --remove refused or failed: $(sed -n '2p' <<< "$verdict")"
      exit 1
      ;;
    *)
      c_err "cfab setup --remove gave no setup envelope (exit $SETUP_RC)"
      exit 1
      ;;
  esac

  c_info "leaving the cfab binary installed (use 'pipx uninstall cfab-cli' manually to remove)"
  c_info "leaving the embedding model in place at ${XDG_DATA_HOME:-$HOME/.local/share}/cfab/models/$EMBED_MODEL"
  c_info "NOT touched: per-branch knowledge/ + planning/, the branch layout, and derived indexes"
  if [[ "${kept:-0}" -gt 0 ]] && ! $DRY_RUN; then
    c_warn "uninstall complete; $kept edited or unmanaged file(s) were kept in place (listed above)"
    exit 3
  fi
  c_ok "uninstall complete (edited files were backed up in the setup folder's backups/)"
}

# ============================================================================
# Deploy driver
# ============================================================================

mode_deploy() {
  echo "======================================"
  echo "CFAB Phase 1 Deploy"
  echo "  source: $SCRIPT_DIR"
  echo "  target: $TARGET (setup components: $COMPONENTS)"
  $DRY_RUN && echo "  mode:   DRY RUN (no changes)"
  echo "======================================"

  # A codex-only deploy reuses the installed CLI and store: it runs its setup call and nothing else.
  if ! $ADAPTER_ONLY; then
    stage0_preflight
  fi

  # Confirmation gate (after pre-flight so the user sees the environment first).
  if ! $DRY_RUN && ! $AUTO_YES; then
    echo
    echo -n "Proceed with the deploy? [y/N] "
    read -r resp
    [[ "$resp" =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 2; }
  fi

  if ! $ADAPTER_ONLY; then
    stage1_install_binary
  fi
  stage_setup
  if ! $ADAPTER_ONLY; then
    # Re-assert WAL now setup has put the store in place (cheap, self-healing).
    resolve_symlinks
    stage1_set_wal
    stage5_deregister_mcp
  fi

  c_hdr "Done"
  echo "  source SHA: $(source_git_sha)"
  $DRY_RUN && echo "  DRY RUN — $ACTION_COUNT action(s) would run; nothing changed."
  echo "  Verify:  cfab setup --check ; cfab --version ; ls ~/.claude/skills/cfab"
}


# ============================================================================
# Dispatch
# ============================================================================

case "$MODE" in
  check)     mode_check ;;
  uninstall) mode_uninstall ;;
  deploy)    mode_deploy ;;
esac

exit 0
