CFAB is installed on this machine and shared with Claude Code. Use the
`cfab` skill for knowledge/planning access through the `cfab` CLI. The store
is `$CFAB_DIR`, defaulting to `~/.cfab`; do not hand-edit its `knowledge/`,
`planning/`, or `backlogs/` records directly.

Knowledge connects indexed projects, directory code-maps, functional systems,
and cross-project integrations. Planning groups work into epics. Quests contain
research shards and a synthesized grail; features have an FRD and may depend on
quests. Completed research feeds the RD, then an implementation plan. Factory
runs execute plans through Init → Execute → QC → Triage; review records manual
testing and sign-off. A planning feature marked `complete` has its plans ready;
`executed` records execution, not human approval.

For project questions, consult `cfab search` (keyword first), then `show` or a
task-specific `context` bundle. Resolve source repositories using
`cfab project path <project-id>` before reading their code. Use `cfab context
status` for planning status and `cfab context overview` for knowledge status
when needed, rather than loading the entire store at every startup.

Explicit terminal workflows: `$cfab-knowledge`, `$cfab-planner`,
`$cfab-factory`, `$cfab-review`, and `$cfab-backlog`. Their specialized custom
agents are installed in `@@CODEX_HOME@@/agents/` and include their gateway
instructions. Load the requested workflow and continue the user's task; preserve
authorization and information already provided. Skills are installed in
`@@SKILLS_DIR@@`.

Available roles:
- Knowledge: `knowledge-index`, `knowledge-systems`, `knowledge-integrations`,
  `knowledge-candidates`.
- Planning: `quest-creator`, `shard-researcher`, `grail-synthesizer`,
  `feature-creator`, `rd-writer`, `plan-writer`.
- Factory: `factory-init`, `factory-stub-author`, `factory-execute`,
  `factory-qc`, `factory-contract-checker`, `factory-triage`,
  `factory-tester`, `factory-fixer`.
- Backlog: `backlog-checker`.

For a requested role, select the configured custom agent if the spawn tool
supports it. Otherwise read its TOML with `tomllib` and include its full
`developer_instructions` in the native subagent task message. Naming a task after
an agent does not load that agent's instructions. Use native subagents rather
than launching another terminal client process.
