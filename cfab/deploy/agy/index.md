## Antigravity (`agy`) initial index execution

Initial indexing runs natively on Antigravity using parallel `invoke_subagent`
waves against the plugin's `index-mapper` and `index-finalizer` agents.

- Ensure the target repository is the session workspace or added via `/add-dir`
  before dispatching workers.
- Never suggest editing Claude Code's `~/.claude/settings.json` or adding broad
  blanket shell approvals; Antigravity manages tool permissions through its own
  session mode and user approvals. Still respect the workflow's strict rule
  against running destructive `cfab` verbs (`index reset`, `index fail`)
  without explicit user confirmation.
- Dispatch at most `--workers N` (default 4, max 8) `index-mapper` subagents
  per wave and wait via reactive wakeup for the wave to complete before calling
  `cfab index next` again. Judge unit completion strictly from the store
  (`cfab index progress`), never from worker prose alone.
