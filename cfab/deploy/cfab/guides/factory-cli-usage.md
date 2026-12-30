# `/cfab-factory` — CLI Factory Usage Guide

The CFAB Factory CLI orchestrator (`/cfab-factory`) runs a full
**Init → Execute → QC → Triage** pipeline directly from Claude Code.
Use it when you want to drive a plan through to completion without
leaving the terminal. Runs show up in cfab-desktop, which reads the
run dirs from disk.

This guide covers: setup, sub-commands, plan reference formats,
artifact locations, and known limitations.

---

## Prerequisites

1. Deploy commands, sub-agents, and factory templates:

   ```bash
   ./cfab/deploy/deploy-cfab-agents.sh
   ```

   This installs `/cfab-factory.md` and the five `factory-*.md`
   sub-agents into `~/.claude/`, and syncs the factory templates
   (bookkeeping package, forked prompts, contract docs) to
   `~/.cfab/templates/factory/`.

2. Make `factory_bookkeeping` importable:

   ```bash
   export PYTHONPATH="$HOME/.cfab/templates/factory:$PYTHONPATH"
   ```

   Verify with:

   ```bash
   python3 -m factory_bookkeeping --help
   ```

---

## Sub-commands

### `run` — Start a new factory pipeline

```text
/cfab-factory run {feature-slug}/{plan-slug}
/cfab-factory run {epic-slug}/{feature-slug}/{plan-slug}
/cfab-factory run /absolute/path/to/{plan}.md
```

The orchestrator:

1. Generates a run id and creates the worktree at
   `~/.cfab/trees/{project}-{run_id_short}/`.
2. Writes the initial `project.json` (phase=initialized) and
   `run-state.json` (status=running, source=cli) via the OBH
   bookkeeping package.
3. Dispatches `factory-init`, then — when the RD has a Unit Test Plan
   — `factory-stub-author`, whose `test-contract.md` bookkeeping locks
   (hash + read-only), then `factory-execute` (test-first against the
   contract, followed by bookkeeping's exit gate and at most one
   re-dispatch), then `factory-qc`, then `factory-triage` in sequence,
   advancing `phase` and refreshing `last_heartbeat_at` between each.
4. After Triage completes, generates `DIFF.md` + `diff.html`, captures
   and prices the run's usage, advances `phase=complete`, writes
   terminal `run-state.json` (status=completed) and `run-metrics.json`,
   checks which of the feature's backlog items the run fixed
   (`backlog-items.json`, only when the feature has planned ones),
   then mirrors `triage-report.md`, `e2e.md`, `qc-report.md`,
   `DIFF.md`, `test-contract.md`, `run-metrics.json` and `backlog-items.json` (those that
   exist) from the run-dir (`~/.cfab/factory/runs/{run_id}/`) to
   `{feature}/factory-runs/{run_id}/` through `cfab
   record-factory-run`, which also appends a `factory_runs[]` entry to
   `feature.json` and sets the matching `plans[].executed = true`.

### `resume` — Resume an interrupted run

```text
/cfab-factory resume {run_id}
```

Picks up from the recorded `phase` in `~/.cfab/factory/runs/{run_id}/project.json`.
Triage uses `{run_dir}/triage-state.md` to resume its fix-test loop from the next
iteration. Resuming a terminal run is refused — clean it up or start
a fresh run.

### `status` — Inspect a single run

```text
/cfab-factory status {run_id}
```

Prints the parsed `run-state.json`: status, phase, qc_status,
triage_status, started_at, completed_at, total_cost_usd,
last_heartbeat_at, dev_branch.

### `cleanup` — Remove a run's artifacts

```text
/cfab-factory cleanup {run_id}
```

Deletes the per-run directory at `~/.cfab/factory/runs/{run_id}/`.
The worktree and feature-dir mirrors are NOT removed automatically
(use `git worktree remove` and a manual `rm -rf` if needed).

### Bootstrap (no arguments)

Invoking `/cfab-factory` with no args reads the schemas and lists
the 10 most recent runs in a status table.

---

## Plan reference formats

The `run` sub-command accepts three forms:

1. **`{epic-slug}/{feature-slug}/{plan-slug}`** — Fully qualified.
   Resolved against `~/.cfab/planning/epics/{epic}/features/{feature}/plans/`.
2. **`{feature-slug}/{plan-slug}`** — Short form. The orchestrator
   searches every epic for a feature with that slug. Errors if
   ambiguous (multiple epics have features with the same slug).
3. **Absolute path to a `.md` file** — Use any plan, including ones
   outside the planning tree. The orchestrator resolves the feature
   dir as `plan_path.parent.parent`.

---

## Artifact locations

After a CLI run completes, artifacts live in two places:

```
~/.cfab/factory/runs/{run_id}/
├── run-state.json          # 15-key contract + CLI source/heartbeat fields
├── project.json            # camelCase contract (schemaVersion:2), phase=complete
├── progress.md             # Execute checkpoints
├── test-contract.md        # stub author's contract; read-only once locked
├── qc-report.md            # written directly by QC sub-agent
├── triage-report.md        # written directly by Triage sub-agent
├── triage-state.md         # Triage working memory (resume key)
├── e2e.md                  # written directly by Triage sub-agent
├── DIFF.md                 # Markdown wrapper of `git diff base...dev`
├── diff.html               # diff2html-rendered version
├── backlog-items.json      # which of the feature's backlog items are fixed (when it has any)
└── run-metrics.json        # measurement record: contract, gate, disputes, usage, cost

{feature}/factory-runs/{run_id}/
├── qc-report.md            # mirrored for the UI Reports tab
├── triage-report.md        # mirrored for the UI Reports tab
├── e2e.md                  # mirrored for the UI Reports tab
├── DIFF.md                 # mirrored
├── test-contract.md        # mirrored durable copy (when the run had a contract)
├── backlog-items.json      # mirrored durable copy; the sign-off closes what is `gone` in it
└── run-metrics.json        # mirrored durable copy
```

No `.factory/` directory is created inside the worktree.

The `feature.json` gets:

- A new `factory_runs[]` entry with 11 contract fields + `source: "cli"` (and `project_id` when the run's project is resolved; preserved on re-recording).
- The matching `plans[]` entry has `executed: true`.

At a review's sign-off the entry also gets `sign_off`, `sign_off_history` and
`hand_off`, the mark of its follow-up: `{signed_at, state, handled_at, by, note}`
with the state `open`, `none` or `handled`. `cfab mark-hand-off-handled` or a
roadmap's log entry sets it to `handled`; recording the run again keeps it.

---

## Known limitations (v1)

- **No live tool-call streaming** — the orchestrator's tool calls are
  not streamed anywhere else. To watch sessions live, use the terminal
  where `/cfab-factory` is running.
- **Cancel from the terminal** — Ctrl-C in the orchestrator's terminal
  is the only way to cancel a CLI run. The orchestrator's SIGINT
  handler writes a terminal `status=cancelled` via bookkeeping.
- **120s Bash timeout on diff generation** — extremely large repos
  may approach the Claude Code Bash timeout. If `DIFF.md` /
  `diff.html` end up missing, the run still completes — only the
  artifacts are skipped.
- **Lock starvation safeguard** — `feature.json` writes use a 30s
  advisory lock timeout. A CLI run that times out on the lock simply
  skips its bookkeeping update with a warning — the run is not failed.
- **`diff.html` renders via CDN** — the generated `diff.html` viewer
  links to `cdn.jsdelivr.net/npm/diff2html` at view time. Opened
  offline the side-by-side view does not render; the raw `DIFF.md`
  alongside it is fully self-contained and remains usable.
- **Deploy overwrites user template edits** — `deploy-cfab-agents.sh`
  uses `cp -fR` to mirror `cfab/templates/factory/` into
  `~/.cfab/templates/factory/`. User-added files under that tree are
  preserved (the copy is non-destructive at the directory level), but
  individual files that ship in the repo will be **overwritten silently**
  on each deploy. If you locally customize a forked phase prompt or a
  bookkeeping module, copy it outside the tree before re-deploying.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| `/cfab-factory: command not found` | Deploy script not run | `./cfab/deploy/deploy-cfab-agents.sh --yes` |
| `python3 -m factory_bookkeeping: No module named factory_bookkeeping` | PYTHONPATH not set | `export PYTHONPATH="$HOME/.cfab/templates/factory:$PYTHONPATH"` |
| Triage seems to loop forever | iteration cap not parsed | Check `~/.cfab/factory/runs/{run_id}/triage-state.md` — at most 5 iterations |
| `feature.json` not updated | Lock timeout (30s) | Check no other process is holding `feature.json.lock`; CLI run will not be re-tried |

---

## Architectural overview

The CLI orchestrator follows the **bookkeeping-tail** pattern:

- ~67% of the work is deterministic file I/O (project.json /
  run-state.json / feature.json writes, DIFF generation, report
  mirroring) handled by the **bookkeeping package**
  (`python3 -m factory_bookkeeping`).
- ~12% is the actual Claude sessions — five sub-agents
  (`factory-init`, `factory-stub-author`, `factory-execute`,
  `factory-qc`, `factory-triage`) dispatched via the Task tool.
- The remaining ~21% is the orchestrator's own bookkeeping invocation
  + sub-agent dispatch logic.

The bookkeeping package is **strictly isolated**: it holds its own copy of
every contract surface (PHASES, run-state schema, project.json fields).

cfab-desktop reads `run-state.json` and the run-dir reports from
disk. The legacy cfab-ui lists runs read-only.
