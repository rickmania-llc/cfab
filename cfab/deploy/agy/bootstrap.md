# CFAB on Antigravity

CFAB is installed on this machine and shared with Claude Code (and Codex, if
installed). Use the `cfab` skill for knowledge/planning access through the
`cfab` CLI. The store is `$CFAB_DIR`, defaulting to `~/.cfab`; never
hand-edit its `knowledge/`, `planning/`, or `backlogs/` records directly.

Knowledge connects indexed projects, directory code-maps, functional systems,
and cross-project integrations. Planning groups work into epics. Quests contain
research shards and a synthesized grail; features have an FRD and may depend on
quests. Completed research feeds one RD per feature, then an implementation
plan. Factory runs execute plans through Init → Execute → QC → Triage → Testing;
review records manual testing and sign-off. A planning feature marked `complete`
has its plans ready; `executed` records execution, not human approval.

For project questions, consult `cfab search` (keyword first), then `show` or a
task-specific `context` bundle. Resolve source repositories using
`cfab project path <project-id>` before reading their code. Use
`cfab context status` for planning status and `cfab context overview` for
knowledge status when needed, rather than loading the entire store at startup.

Explicit workflows (activate only when requested):
- `/cfab-knowledge` — code-maps, systems, integrations, candidates
- `/cfab-index` — initial full repository index
- `/cfab-planner` — epics, quests, shards, grails, features, RDs, plans, roadmaps
- `/cfab-factory` — automated plan execution pipeline
- `/cfab-review` — completed factory run review and sign-off
- `/cfab-backlog` — per-project bug, fix, and vulnerability backlogs
- `/cfab-sessions` — the list of running sessions, to go to another one

All 21 specialized CFAB agents are installed in `@@PLUGIN_DIR@@/agents/` and
exposed natively to `invoke_subagent` by `TypeName`:
- Knowledge & Index: `knowledge-index`, `knowledge-systems`,
  `knowledge-integrations`, `knowledge-candidates`, `index-mapper`,
  `index-finalizer`
- Planning: `quest-creator`, `shard-researcher`, `grail-synthesizer`,
  `feature-creator`, `rd-writer`, `plan-writer`
- Factory: `factory-init`, `factory-stub-author`, `factory-execute`,
  `factory-qc`, `factory-contract-checker`, `factory-triage`,
  `factory-tester`, `factory-fixer`
- Backlog: `backlog-checker`

Delegate to these roles via `invoke_subagent` with `TypeName: "<role>"`.
Use `invoke_subagent` rather than spawning nested `agy`, `claude`, or `codex`
CLI processes.
