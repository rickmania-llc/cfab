## CFAB on Codex

Use the installed `cfab` executable through Codex's shell execution tools.
The user's instructions and authorization take precedence over workflow
defaults. Continue an already specified task without repeating the workflow's
opening menu or asking again for information or approval already supplied.

The workflows below are generated from CFAB's Claude Code sources. Their
domain rules, document contracts, and ownership boundaries apply on Codex.
Use these Codex execution conventions wherever a source workflow describes a
client tool:

- Read files with shell/file tools; search with `rg` / `rg --files`; edit source
  or permitted workspace files with `apply_patch` or the available file tools.
  A prohibition on editing a path also prohibits changing it through the shell.
- Use Codex's web search capability for external research when available.
- Ask questions using the available user-input tool, or a concise question in
  the conversation. Do not invoke a tool that is unavailable in the current mode.
- Delegate to the named custom agent using Codex's subagent tools. The installed
  roles live in `@@CODEX_HOME@@/agents/`. Select the role using the actual spawn
  tool's agent selector when it provides one. If it only accepts task names and
  messages, read that role's TOML with `tomllib`, extract `developer_instructions`,
  and include those instructions in the delegated task. A task name alone does
  not load a role. Never launch a nested `codex` or `claude` CLI as a substitute
  for the native subagent tools.
- Supply identifiers, requested mode, source/workspace paths, output ownership,
  and the specific task to each worker. These generated roles already include
  the CFAB gateway contract; they do not depend on Claude's skill preloader.
- Planning and knowledge workers remain sequential and do not delegate further.
  Factory QC and triage may delegate their prescribed research/verification
  tasks. Bound each wave to the available agent slots, releasing finished
  workers before launching the next wave. Retain every lens and verification
  step if the four lenses must run in smaller batches. If delegation is disabled,
  report the unavailable capability; do not silently skip independent reviews.
- Use the current session model by default. Only set native model/reasoning
  options when the user or explicit Codex model-tier configuration requests it
  and the spawn tool supports those options. Text saying `model: ...` inside a
  task message is not a model selection. Never pass Claude model aliases to Codex.
- Set the execution tool's working directory explicitly for every repository
  command. A `cd` in one shell call does not change a later call's directory.
- For commands with a ten-minute deadline, use a real process timeout such as
  `timeout --signal=TERM --kill-after=10s 600s ...`. Tool yield/poll intervals are
  not process deadlines. Track a yielded process by its session ID, wait for its
  exit, and inspect its exit status before proceeding. Do not detach checks with
  `&` or `nohup`. A timeout is recorded as `crashed: timeout`, not a passing check.
  Explicitly requested log tails may stay in a tracked session until stopped.

Use `CFAB_DIR` when configured; otherwise use `~/.cfab`. Resolve store and
workspace paths once for the task and pass them explicitly to workers. Factory
bookkeeping must receive the same `CFAB_DIR`. Branch operations still select
the system-wide active store; do not switch branches as an implicit setup step.
Do not run two writers against the same planning entity or factory workspace.

Only `knowledge/`, `planning/`, and `backlogs/` are gated data: use `cfab` for
their reads and writes. Shared templates/guides and authorized factory run/worktree files can be
read directly. Factory workers may also read the exact plan/RD paths supplied
by their orchestrator. These specific exceptions qualify broad wording about
never reading anything under `~/.cfab`; they do not allow raw registry edits.

Persist handoffs in CFAB artifacts and run IDs. Reload the appropriate
`cfab context` / `show` view when resuming in another session; native chat
history and temporary agent handles are not the shared planning state.
