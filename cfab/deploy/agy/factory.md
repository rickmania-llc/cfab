## Antigravity (`agy`) factory execution

Use the translated phase prompts under this skill's `references/prompts/`.
Do not load the shared templates' phase prompts, which are written for Claude
Code. The shared `factory_bookkeeping` Python package, run-state schema, and
`project.json` contract remain the same ones used by the existing terminal
system.

Resolve the model tiers through bookkeeping before any run or resume:
the workflow calls
`resolve_models --client agy --config @@GEMINI_CONFIG@@/cfab/factory-config.json`
wherever it calls `resolve_models`, prints its warnings, and stops — with no
bootstrap and no re-dispatch — on `ok: false`, printing every error.
The resolver validates every tier against Antigravity's native subagent tiers
(`default`, `inherit`, `pro`, `flash`, `flash_lite`) and rejects Claude Code or
Codex model names. A missing file or key, or the value `default` / `inherit`,
means omit `Model` (or pass `Model: "inherit"`) so the subagent inherits the
session's exact model and reasoning effort. With no `cross_check` tier set, QC
reports the sweep as skipped. Choosing a tier for a role is an edit to
`@@GEMINI_CONFIG@@/cfab/factory-config.json`; no code changes, and nothing
else needs regenerating. Do not create a config merely to record these defaults.
This isolates Antigravity settings from Claude Code's `~/.cfab/factory/config.json`.

The resolver also returns `effort`, a Claude Code per-dispatch parameter:
Antigravity's `invoke_subagent` does not accept a per-dispatch effort argument,
so ignore per-phase `effort` when calling `invoke_subagent`; the session's own
`--model` and `--effort` govern subagents running on `inherit`.

Token usage and cost capture ARE supported on Antigravity: pass `--client agy`
and `--config @@GEMINI_CONFIG@@/cfab/factory-config.json` to bookkeeping's
finalize/measure commands. The `agy` usage adapter reads local transcripts from
`~/.gemini/antigravity-cli/brain/*/`, walks spawned subagent conversations by
`conversationId`, and prices tokens from `usage_prices.models` in
`@@GEMINI_CONFIG@@/cfab/factory-config.json` keyed by exact model identifiers
(for example `gemini-4-neon-high`, `gemini-4-carbon-medium`).

Before dispatch, give each phase its exact worktree directory and require every
source/git/test command to run inside that directory (`cd "<worktree_path>" && ...`).
Use absolute paths for run metadata. Invoke bookkeeping with
`PYTHONPATH="${CFAB_DIR:-$HOME/.cfab}/templates/factory" python3 -m factory_bookkeeping`.
Do not pass `--pid $$` from a transient shell; omit optional `--pid` unless a
durable supervising process is actually known.

While a phase subagent runs, rely on Antigravity's reactive wakeup rather than
polling in a loop. Refresh the bookkeeping heartbeat before dispatching each
phase and upon receiving phase/wave results (you may optionally use `schedule`
with a timer condition on the subagent's `conversationId` if a phase is
expected to run longer than the heartbeat window, never shell `sleep`). Wait
for a phase subagent's completion message before advancing to the next phase.

QC cannot modify source code, but must write its report to the assigned run
directory. Preserve both requirements: `factory-qc` needs `run_command` for
lint, type-check, tests, bookkeeping, and writing `{factory_dir}/qc-report.md`,
while strictly never mutating source files or git state. The stub author is the
same: it changes nothing in the worktree but writes `test-contract.md` into the
assigned run directory. Lens and checker workers return structured records only
(spawn them read-only with `define_subagent(..., EnableWriteTools=false, EnableSubagentTools=false)`
or `TypeName: "research"` when no shell probes are needed, and forbid any tree
or store writes). QC and triage write `findings.json` only through bookkeeping
(`write_findings`, `triage_outcomes`), and `factory-contract-checker` records
its decision through `add_contract_decision`. No worker writes run state or
store records directly.

The testing phase uses `factory-tester` and `factory-fixer`, installed in the
same plugin. Test checkers, fixer self-check lenses, and fixer checkers run as
nested subagents in waves of at most 8. The tester's case agents run as nested
subagents too, one per case of a batch, at most 4 at once. Case agents need
write tools, unlike checkers: spawn them with `EnableWriteTools: true` and
`EnableSubagentTools: false`, and let them write only their case's evidence,
spec and result file. When the harness cannot run them at the same time, the
tester has to use 1 for `parallel_cases`. Ask the launch-time track question with
`ask_question` (or plain text if there are more than three tracks, listing every
track so the user can name any track id).

At an environment pause the session prints the pause report and ends its turn:
it keeps no wait loop or timer running. The user answers `resume`,
`skip testing`, or `cancel` in the same conversation, or later with
`/cfab-factory resume {run_id}`.

Long environment steps (build, deploy, readiness, and reach, under the tester's
`## Environment Step Timeouts`) run under
`timeout --signal=TERM --kill-after=30s <N>s ...` via `run_command` with
`NotificationTimeoutSeconds` set; exit code 124 means the detection timeout
expired (a failed step). The log and exit-code files the tester names still
apply, and a replay's output goes only to its private log. `playwright-cli` and SSH run through `run_command` as the project's test
instructions specify. Listed files are placed and removed only by bookkeeping's
`test_files`; no worker prints or copies one.

After the finalize and before the last step, the workflow's step 13C confirms the
feature's backlog items. Run the `backlog-checker` role in confirm mode through `invoke_subagent`, at
most 6 items for each agent and at most 4 at once; they return records and write
nothing. Then call `cfab backlog confirm {run_id} --checks-file -` once with all
records. Without planned items the step starts no agent. A failure there is shown
and never stops the run.

Keep `source=cli`, the existing report headings/verdicts, and all bookkeeping
contracts. Final planning-store publication is still `cfab record-factory-run`.
On resume, load the recorded run and continue its phase; do not create another
run or worktree merely because Claude Code or Codex created the original one.
