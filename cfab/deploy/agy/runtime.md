## CFAB on Antigravity (`agy`)

Use the installed `cfab` executable through `run_command`.
The user's instructions and authorization take precedence over workflow
defaults. Continue an already specified task without repeating the workflow's
opening menu or asking again for information or approval already supplied.

The workflows below are generated from CFAB's Claude Code sources. Their
domain rules, document contracts, and ownership boundaries apply on Antigravity.
Use these Antigravity execution conventions wherever a source workflow describes
a client tool:

- Read files with `read_file`; create files with `write_file`; modify files with
  `edit_file`; search with `run_command` (`rg` / `rg --files` / `find`).
  A prohibition on editing a path also prohibits changing it through `run_command`.
- Use `search_web` for external research when available.
- Ask structured multiple-choice questions with `ask_question`; ask trivial
  yes/no or open-ended questions directly in plain text.
- Delegate to the named custom agent using `invoke_subagent` with
  `TypeName: "<agent-name>"`. All 21 CFAB agents are installed in the
  `cfab` plugin at `@@PLUGIN_DIR@@/agents/`. Never launch a nested `agy`,
  `claude`, or `codex` CLI process as a substitute for `invoke_subagent`.
- For read-only nested workers (such as QC lenses, checkers, and traceability
  agents) that do not have a dedicated static agent file, either call
  `define_subagent` with `EnableWriteTools: false` and `EnableSubagentTools: false`
  or invoke `TypeName: "research"` / `"self"` with explicit read-only rules as
  prescribed by the phase prompt.
- Case agents need write tools, unlike checkers: the factory tester spawns each
  one with `EnableWriteTools: true` and `EnableSubagentTools: false`. They drive
  one test case with `run_command` and write only their case's evidence, spec and
  result file.
- Antigravity delivers subagent results and background task completions via
  reactive wakeup — **never poll in a loop or run shell `sleep`**. After
  dispatching a batch of subagents, end your turn (call no more tools) or
  perform independent work until all expected results arrive.
- Supply identifiers, requested mode, source/workspace paths, output ownership,
  and the specific task to each worker. The complete `cfab` CLI gateway
  reference is installed at `@@PLUGIN_DIR@@/skills/cfab/references/workflow.md`.
- Planning and knowledge workers remain sequential and do not delegate further.
  Initial indexing (`/cfab-index`) fans out `index-mapper` workers in parallel
  waves (default 4, max 8). Factory QC, triage, tester, and fixer dispatch their
  prescribed nested lenses and checkers in parallel waves of at most 8, waiting
  for each wave to complete before starting the next.
- Subagent model selection uses `invoke_subagent`'s `Model` parameter, which
  accepts `"inherit"` (default — inherits the parent session's exact model and
  reasoning effort), `"pro"`, `"flash"`, or `"flash_lite"`. Text saying
  `model: ...` inside a prompt is not a model selection. Never pass Claude or
  Codex model names to Antigravity.
- Every `run_command` call starts in a fresh shell session (`cd` does not
  persist across calls). Pass explicit repository/worktree paths or prefix
  commands with `cd "<worktree_path>" && ...` in every call.
- For commands with a ten-minute deadline, wrap the command in a real process
  timeout such as `timeout --signal=TERM --kill-after=10s 600s ...`. Use a
  high `WaitMsBeforeAsync` (e.g. `10000`) and set `NotificationTimeoutSeconds`
  so the system notifies you if a command runs long. Never detach checks with
  `&` or `nohup`. A timeout (exit 124) is recorded as `crashed: timeout`, not a
  passing check. Explicitly requested log tails may use `IsDaemon: true` and be
  stopped via `manage_task` when finished.

Use `CFAB_DIR` when configured; otherwise use `~/.cfab`. Resolve store and
workspace paths once for the task and pass them explicitly to workers. Factory
bookkeeping must receive the same `CFAB_DIR`. Branch operations still select
the system-wide active store; do not switch branches as an implicit setup step.
Do not run two writers against the same planning entity or factory workspace.

Only `knowledge/`, `planning/`, and `backlogs/` are gated data: use `cfab` for
their reads and writes. Shared templates/guides and authorized factory
run/worktree files
can be read directly. Factory workers may also read the exact plan/RD paths
supplied by their orchestrator. These specific exceptions qualify broad wording
about never reading anything under `~/.cfab`; they do not allow raw registry
edits.

Persist handoffs in CFAB artifacts and run IDs. Reload the appropriate
`cfab context` / `show` view when resuming in another session; native chat
history and temporary subagent conversation IDs are not the shared planning state.
