## Codex factory execution

Use the translated phase prompts under this skill's `references/prompts/`.
Do not load the shared templates' phase prompts, which are written for Claude Code. The
shared `factory_bookkeeping` Python package, run-state schema, and project.json
contract remain the same ones used by the existing terminal system.

Resolve the model tiers through bookkeeping before any run or resume:
the workflow calls
`resolve_models --client codex --config @@CODEX_HOME@@/cfab/factory-config.json`
wherever it calls `resolve_models`, prints its warnings, and stops — with
no bootstrap and no re-dispatch — on `ok: false`, printing every error.
The resolver validates every tier by Codex name pattern and rejects
models of the other harness. A missing file or key, or the value
`default`, means inherit the session model: with `verify` unset (as with
no config at all) every role runs on the session model, and with no
`cross_check` tier QC reports the sweep as skipped. Choosing a model for
a tier is an edit to `@@CODEX_HOME@@/cfab/factory-config.json`; no code
changes, and nothing else needs regenerating. Do not create a config
merely to record these defaults. This isolates Codex model names from
Claude Code's config. The resolver also returns `effort`, a Claude Code
dispatch parameter: Codex ignores it, and Codex's own configuration sets
reasoning effort. The optional `usage_prices` block that prices a
run's recorded token usage is read from this same file (bookkeeping
receives it as `--config`), keyed by the exact model identifiers Codex
reports. No usage adapter exists for `--client codex`, so a Codex run
records its usage as empty, with a reason, and completes normally.

Before dispatch, give each phase its exact worktree directory and require every
source/git/test command to use it as the execution tool's working directory.
Use absolute paths for run metadata. Invoke bookkeeping with
`PYTHONPATH="${CFAB_DIR:-$HOME/.cfab}/templates/factory" python3 -m factory_bookkeeping`.
Do not use the PID of a transient shell as the orchestrator PID: omit optional
`--pid` unless a durable supervising process is actually known.

While a phase runs, wait using bounded native subagent waits and refresh the
bookkeeping heartbeat between waits (approximately every ten seconds when the
tool permits). A heartbeat may overlap a worker; a phase transition must wait
for that worker's successful completion. Close/release completed native workers
where supported so later phases and nested lens waves have available slots.

QC cannot modify source code, but must write its report to the assigned run
directory. Preserve both requirements instead of selecting a blanket read-only
filesystem mode that prevents report creation. The stub author is the same: it
changes nothing in the worktree but must write its test contract
(`test-contract.md`) into the assigned run directory, so do not select a blanket
read-only mode for it either. Lens and checker workers return records; QC and
triage write `findings.json` only through bookkeeping (`write_findings`,
`triage_outcomes`), and the contract checker is a role like the others: it
records its decision through `add_contract_decision`. No worker writes reports,
run state, or store records.

The testing phase adds two roles like the others, `factory-tester` and
`factory-fixer`, installed from the same sources. The test checkers, the
fixer's self-check lenses and its checkers are their nested workers,
bounded by the available agent slots like QC's. The tester's case agents are
its workers too: case agents are nested workers of the tester that each drive
one case and, unlike checkers, write files, but they write only their case's
evidence, spec and result file. Wait for every case agent of a batch and
release it before the next batch. The tester has to use 1 for `parallel_cases`
when no slot is free for them. Ask the launch-time
track question through the user-input capability, beside the branch
questions; with more than three tracks the question text lists every
track and a free-text answer may name any track id.

At an environment pause the session prints the pause report and ends its turn:
it keeps no wait loop and refreshes no heartbeat. The user answers
`resume`, `skip testing` or `cancel` in the same conversation, or later
with `$cfab-factory resume {run_id}`.

Long environment steps (build, deploy, readiness and reach, under the
tester's `## Environment Step Timeouts`) run as tracked `timeout` processes:
start the step's command under
`timeout --signal=TERM --kill-after=30s <N>s ...` in a tracked shell
session, poll that session until it exits, and read its exit status;
124 means the detection timeout expired, a failed step. The log and
exit-code files the tester names still apply, and the timeouts only
detect hangs. A replay's output goes only to its private log, never to the
session you poll. `playwright-cli` and SSH run from the Codex shell exactly as the project's instructions say;
the tester names no test tool of its own. Listed files are placed and
removed only by bookkeeping's `test_files`; no worker prints or copies one.

After the finalize and before the last step, the workflow's step 13C confirms the
feature's backlog items. Run the `backlog-checker` role in confirm mode as native subagents, at
most 6 items for each agent and at most 4 at once; they return records and write
nothing. Then call `cfab backlog confirm {run_id} --checks-file -` once with all
records. Without planned items the step starts no agent. A failure there is shown
and never stops the run.

Keep `source=cli`, the existing report headings/verdicts, and all bookkeeping
contracts. Final planning-store publication is still `cfab record-factory-run`.
On resume, load the recorded run and continue its phase; do not create another
run or worktree merely because Claude Code created the original one.
