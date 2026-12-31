# CFAB Claude Skills

This directory contains the 8 CFAB **skills** for Claude Code: one gateway skill,
the four orchestrators that used to live in `claude-commands/` as flat command
files, `cfab-backlog/`, which manages per-project backlogs, `cfab-index/`, which
runs the initial index of a project, and `cfab-sessions/`, which shows the list
of running sessions.

Each skill is a *directory* containing a `SKILL.md`. **The directory name is the
slash command** — `cfab-planner/` is what makes `/cfab-planner` exist. The
`name:` field in the frontmatter is a display label only, so renaming a directory
renames the command. Treat these directory names as load-bearing.

## Available Skills

| Directory | Command | Purpose |
|-----------|---------|---------|
| `cfab/` | *(none — model-invocable)* | The `cfab` CLI gateway: every write verb, read view, search, and path-resolution call over the `~/.cfab/` store. Preloaded by all 21 sub-agents. |
| `cfab-planner/` | `/cfab-planner` | Planning layer — epics, quests, features (also made of backlog items), RDs, plans |
| `cfab-knowledge/` | `/cfab-knowledge` | Knowledge layer — code-maps, systems, integrations, candidates |
| `cfab-factory/` | `/cfab-factory` | CLI factory orchestrator — Init → Execute → QC → Triage against an implementation plan, with artifacts byte-compatible to the UI-launched factory |
| `cfab-review/` | `/cfab-review` | Review layer — the closing partner for a factory run; reads the three quality reports and walks the developer through manual testing and sign-off |
| `cfab-backlog/` | `/cfab-backlog` | Backlog layer — six jobs: check, fill, add, list, and export per-project backlogs of bugs, fixes, and vulnerabilities, and compare a list from another person |
| `cfab-index/` | `/cfab-index` | The initial index of a project — registers the repository, shows the plan, maps every directory with parallel workers and finalizes the code-map |
| `cfab-sessions/` | `/cfab-sessions` | The list of running sessions — answered by the CFAB hook before the agent sees it; the skill's text is only read when that hook did not run |

Each orchestrator's `SKILL.md` is the authoritative reference for its own actions,
intent routing, and dispatch templates — that detail lives in the skill body, not
here.

## Frontmatter conventions

The five orchestrators (`cfab-planner`, `cfab-knowledge`, `cfab-factory`,
`cfab-review`, `cfab-backlog`) and `cfab-sessions` carry:

```yaml
disable-model-invocation: true    # explicit launch only — never auto-triggered
allowed-tools: Bash(cfab *)     # grants (never restricts); turn-scoped
```

`disable-model-invocation` keeps a multi-turn interactive session from firing on
its own. They deliberately do **not** set `context: fork` — they are main-thread
sessions, not one-shot workers.

The `cfab` gateway skill carries `name` + `description` **only**. It must never
gain `disable-model-invocation`: disabled skills cannot be preloaded, and every
sub-agent preloads it. That failure would be silent — no deploy-time error, just
sub-agents that quietly lost their CLI surface.

`cfab-index` is the one orchestrator without `disable-model-invocation`:
`/cfab-knowledge` hands off by loading it, and a disabled skill cannot be
loaded by the model. A narrow description takes the flag's place, naming the one
job and what the skill is not for.

`allowed-tools` is turn-scoped and only supplements the invoking turn; it never
reaches a sub-agent. Session-wide prompt smoothness comes from a settings-level
`Bash(cfab *)` allowlist. An initial index run is the exception: its workers
read untrusted repository text, so `cfab-index` asks for one rule per verb the
run calls in the user's own settings, which leaves the verbs that reset or
delete store data behind a prompt.

## Sub-agents

Sub-agents are **not** slash commands — they are spawned via the Task tool, and
their sources live in `../claude-agents/` (deployed to `~/.claude/agents/`). All
21 preload the gateway skill:

```yaml
skills:
  - cfab
```

They omit `tools:` (inherit everything) and omit `model:` — model policy belongs
to the dispatch layer and install-local config, not to agent frontmatter.

The planner and knowledge orchestrators sequence their sub-agents one at a time
and those workers delegate no further. That is a convention of those two
pipelines, not a platform limit: nested sub-agents are supported (depth via
`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`), and `factory-qc`/`factory-triage` are
the sanctioned exception — they nest internally for their lens/skeptic fan-out.
`/cfab-index` is different again: it dispatches its `index-mapper` workers in
parallel, one per unit, under a cap (four by default).

## Installation

```bash
# Preview what will be deployed
./cfab/deploy/deploy-cfab-agents.sh --dry-run

# Deploy skills and sub-agents to ~/.claude/
./cfab/deploy/deploy-cfab-agents.sh

# Verify
ls ~/.claude/skills/ ~/.claude/agents/
```

Stage 3 discovers every subdirectory here that contains a `SKILL.md` and copies
the whole directory to `~/.claude/skills/<name>/`; Stage 2 deploys
`../claude-agents/*.md`. Adding a new skill directory or agent file deploys
automatically — no script edit required. This `README.md` is not a skill
directory, so discovery skips it.

The installer is deliberately dumb: it copies whole directories and never injects
or rewrites frontmatter. Anything a deployed skill needs must be baked into the
source here.

`~/.claude/skills/` is a **shared** parent that may also hold unrelated
skills, which is why `--uninstall` only ever removes the
subdirectories its own manifest records as CFAB skills — and only those that are
direct children of that parent, and only once empty. It never removes the parent.

## Migrating from the command files

The previously installed `~/.claude/commands/cfab-*.md` files are left in place
and are harmlessly shadowed — on a name clash, the skill wins. That makes the
cutover reversible: removing the skill directories restores the old behavior. A
later release retires the stale command files.

## Data store

Everything reads and writes through the `cfab` CLI into `~/.cfab/` — see the
gateway skill (`cfab/SKILL.md`) for the store layout and the full verb surface.
Agents never touch store files directly.
