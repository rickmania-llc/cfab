# CFAB Deploy

## Codex terminal support

On a machine where CFAB is already deployed, add the Codex terminal adapter:

```bash
./cfab/deploy/deploy-cfab-agents.sh --target codex --dry-run
./cfab/deploy/deploy-cfab-agents.sh --target codex --yes
./cfab/deploy/deploy-cfab-agents.sh --target codex --check
```

Start a new Codex terminal session after installing. Use `$cfab-knowledge`,
`$cfab-planner`, `$cfab-factory`, `$cfab-review`, or `$cfab-backlog`; the `cfab` gateway
skill also applies to ordinary CFAB knowledge/planning requests. All nineteen
specialized roles are available as custom agents. `/cfab-index` and its two
agents, `index-mapper` and `index-finalizer`, and `/cfab-sessions` are not for
Codex: the adapter leaves them out and prints a `SKIP` line for each. If the terminal's spawn tool
does not expose a named-role selector, the runtime instructions tell Codex how
to include the installed role instructions in a native delegated task.

The adapter generates its files from `claude-skills/`, `claude-agents/`, and the
factory phase prompts, applying the small runtime overlays in `codex/`. Maintain
domain workflows in those existing sources and rerun the installer; generated
copies are not separate workflow sources.

| Artifact | Codex destination |
|----------|-------------------|
| Six skills, invocation policies, workflow references | `~/.agents/skills/cfab*/` |
| Four translated factory phase prompts | `~/.agents/skills/cfab-factory/references/prompts/` |
| Nineteen custom agents, with gateway instructions included | `$CODEX_HOME/agents/*.toml` (default `~/.codex/agents/`) |
| Small CFAB startup introduction | Managed block in `$CODEX_HOME/AGENTS.md`, or the active `AGENTS.override.md` |
| Deployment manifest and backups | `$CODEX_HOME/cfab/` |

`--target codex` runs one call, `cfab setup --payload <this directory>
--components codex`, with the installed `cfab` (pipx's bin directory first,
then `PATH`); it needs Python 3.11+ and the shared factory
bookkeeping/schema assets in the store, which a Claude deploy (or `cfab
setup`) places first. Without `codex` on `PATH`, or when the adapter fails, the
reason is shown and the deploy still exits 0. It reuses the installed
CLI and store. It does not reinstall Python packages, change Claude files,
edit either client's permissions/config, switch store branches, register MCP
servers, change planning/knowledge data, or modify UI/desktop applications.
The current client's execution permissions still apply.

The five explicit orchestration skills preserve Claude's explicit-invocation
policy through Codex's `agents/openai.yaml`. Model settings inherit the active
Codex session. Optional Codex-specific factory tiers may be placed in
`$CODEX_HOME/cfab/factory-config.json`:

```json
{"model_tiers": {"primary": "default", "lens": "default", "verify": "default"}}
```

Use only model identifiers supported by the local Codex harness. Missing settings
mean inherit; Claude's factory model configuration is not read by this adapter.
Factory reports, run IDs, bookkeeping, and `source=cli` remain compatible with
the existing terminal workflow. Review can use the already installed local
`playwright-cli` skill when browser work is explicitly requested; the Codex
adapter does not install or launch that optional dependency.

Uninstall only this adapter with `--target codex --uninstall --yes`. Uninstall
preserves edited artifacts (exit 3) and unrelated skills, agents, configuration,
and global instructions. Redeploy backs up changed owned files outside discovery
directories; unmanaged name collisions are reported before changing anything.
`--dry-run` and `--check` make no changes. Exit codes are 0 success (a skipped
adapter included), 1 a refused or failed `cfab setup`, 2 cancellation, and 3
drift on `--check` or, on `--uninstall`, edited artifacts kept in place.

The default target remains `claude`, the deployment described below. `--target
both` runs that full deployment with the Codex adapter in the same `cfab setup`
call (`--components store,claude,codex,sessions`). It is unnecessary when only adding
Codex to an existing installation.

Adapter regression tests (temporary homes; no live store changes):

```bash
python3 -m unittest discover -s cfab/deploy/tests -p 'test_codex_*.py'
bash cfab/deploy/tests/deploy-cfab-agents.test.sh
```

## Existing Claude deployment

`deploy-cfab-agents.sh` is the **single, orchestrated installer** for CFAB
Phase 1 (the CLI gateway). It is the only script that writes outside the project
source tree.

It replaces the four disjoint installers that used to be run by hand — this
script's old copy-only mode, a manual `cp -r` of the scaffold, three manual
`pipx install`s, and a manual `claude mcp add` — with one idempotent,
branch-aware, five-stage run.

---

## Quick start

```bash
cd cfab/deploy

./deploy-cfab-agents.sh --dry-run   # preview every stage; change nothing
./deploy-cfab-agents.sh             # run all five stages (prompts to confirm)
./deploy-cfab-agents.sh --yes       # run all five stages, no prompt
```

Prerequisites:

- `pipx`, `claude` and `python3` on `PATH` (checked in Stage 0).
- Nothing else: the `~/.cfab` → `~/.cfab-branches/{branch}` layout is created
  on a fresh account, or migrated from a plain `~/.cfab` directory, by
  `cfab setup` in Stages 2–4 (see [cfab setup](#cfab-setup)).

---

## What it does — the five stages

| Stage | Action |
|-------|--------|
| **0 — Pre-flight** | Verify tooling + source trees. Resolve `~/.cfab` explicitly with `readlink` and locate the `_shared/` invariant target. Detect a running `cfab-mcp` process (advisory — `cfab setup` refuses to migrate a plain store while one runs; the deploy never restarts it). |
| **1 — Install binary** | `pipx install --force` the `cfab` CLI — no extra and no extra package index; the ONNX Runtime search runtime is a core dependency. An existing `cfab-cli` environment that still holds the old torch stack is removed once first (`pipx uninstall cfab-cli`). After the install, a leftover environment of the retired legacy indexer is removed when one exists (`pipx uninstall cfab-index`; a failure is a warning). Then `cfab model fetch` places the `all-MiniLM-L6-v2` embedding model (see [Embedding model](#embedding-model)); a failed fetch is a warning and semantic search degrades to keyword until it succeeds. Set `knowledge.db` to `journal_mode=WAL` so migrated CLI writes don't block on the retained MCP/UI. |
| **2–4 — cfab setup** | First the three retired legacy command files are removed from `~/.claude/commands` (no command files are copied — the orchestrators ship as skills; `--target codex` skips this). Then one call: `cfab setup --payload <this directory> --components store,claude,sessions` (`store,claude,codex,sessions` for `--target both`, `codex` for `--target codex`), with the checkout's files as they stand. Setup creates or migrates the branch layout, mirrors `templates/`, `guides/`, `scripts/` and `CLAUDE.md` into `~/.cfab-branches/_shared/` with pruning (frozen `factory-v*` versions and Python caches kept), writes `templates/factory/DEPLOY.json` and fills missing model tiers, places every agent and skill file, runs the Codex adapter when selected, places the session helper and its hooks, and writes the deployment record. The helper's line in the shell's start-up file is never added here: setup asks for it only in a terminal of its own, so run `cfab sessions on` once after the first deploy. Its readable summary is shown as the stage's output; a refusal or failure stops the deploy with exit 1. The journal mode is re-asserted afterwards. |
| **5 — MCP deregistration** | The single non-additive cutover, fired **last** and **gated**: proceeds only when no *deployed* agent/command references `mcp__cfab-mcp__`. Then removes all three registrations. **Keeps the `cfab-mcp` binary installed.** If the gate isn't clean, Stage 5 is skipped with a report — the deploy still succeeds. |

Setup's **record** (`~/.cfab-branches/_setup/record.json`) replaces the old
deploy manifest: it holds the CLI version, the time, the payload's origin, commit,
dirty flag and digest, and every deployed file with its checksum, and it is what
`--check` and `--uninstall` read. A manifest left by an earlier deploy is adopted
on the first run and then deleted.

**CLI changes need Stage 1.** `cfab-cli` is a non-editable `pipx` install, so a
source change to it — for example a new entry in `record-factory-run`'s
`REPORT_FILES` mirror list, such as the run's `test-contract.md` and
`run-metrics.json` — reaches a machine only when Stage 1 re-runs
`pipx install --force` of `cfab-cli`, with no extra and the default package
index only. Stage 1 then runs `cfab model fetch`, which downloads nothing when
a verified copy of the model is already in place.
Template, agent and skill changes need Stages 2–4 only.

---

## Flags

| Invocation | Purpose |
|-----------|---------|
| `./deploy-cfab-agents.sh` | Interactive — run all five stages with a confirm prompt. |
| `--yes` | Run all five stages, skip the prompt. |
| `--dry-run` | Print every stage's planned operations; **mutate nothing**. |
| `--check` | `cfab setup --check` with the same payload and components (one line per difference), then the journal-mode and model checks; mutate nothing. |
| `--uninstall` | Keeps its prompt, then `cfab setup --remove` with the same components: removes what the record lists, backing up an edited file in `_setup/backups/` first; never deletes live data or the layout; never re-registers the MCP. |
| `-h`, `--help` | Usage. |

**Exit codes:** `0` success · `1` pre-flight failure, or a refused or failed
`cfab setup` (also a CLI that does not know `setup` yet, outside a dry run) ·
`2` cancelled · `3` `--check` detected drift (diagnostic; nothing mutated).

---

## Where things land

```
~/.claude/
├── agents/*.md                   # cfab setup (MCP-stripped, preload the cfab skill)
├── commands/cfab-*.md          # NOT deployed — pre-migration copies, left in
│                                 #   place and shadowed by the skills (reversible)
└── skills/                       # cfab setup — SHARED parent (may hold other skills)
    ├── cfab/SKILL.md           #   the CLI gateway
    ├── cfab-planner/SKILL.md   #   /cfab-planner
    ├── cfab-knowledge/SKILL.md #   /cfab-knowledge
    ├── cfab-factory/SKILL.md   #   /cfab-factory
    ├── cfab-review/SKILL.md    #   /cfab-review
    ├── cfab-backlog/SKILL.md   #   /cfab-backlog
    ├── cfab-index/SKILL.md     #   /cfab-index
    ├── cfab-sessions/SKILL.md  #   /cfab-sessions
    └── cfab-hooks/             #   no skill: the plugin whose hooks register sessions

~/.local/share/cfab/sessions/   # cfab setup — the session helper (see sessions/README.md)

~/.cfab-branches/_shared/       # cfab setup (invariants, symlinked into each branch)
├── templates/                    #   incl. planning/schemas.md + deliverable templates
│   └── factory/DEPLOY.json       #   pipeline version, commit, dirty, deployed_at
├── guides/                       #   incl. factory-cli-usage.md
├── scripts/
└── CLAUDE.md

~/.cfab-branches/_setup/        # cfab setup's own folder (never a branch)
├── record.json                   #   the deployment record
└── backups/<UTC timestamp>/      #   edited files, copied before setup replaced or removed them

~/.cfab/                        # active branch (via symlink)
├── knowledge/  planning/  backlogs/  # per-branch, SACROSANCT — never clobbered
├── factory/config.json           # missing model tiers filled in; set values kept
└── knowledge.db                  # set to WAL in Stage 1 and after setup; never clobbered

${XDG_DATA_HOME:-~/.local/share}/cfab/models/all-MiniLM-L6-v2/
├── model.onnx                    # Stage 1 (`cfab model fetch`); outside the store,
└── tokenizer.json                #   shared by every branch, never in the record
```

The three MCP registrations Stage 5 removes:

- **(A)** `~/.claude.json` → `mcpServers.cfab-mcp` (user scope)
- **(B)** `~/.claude.json` → `projects["$HOME"].mcpServers.cfab-mcp` (duplicate)
- **(C)** `~/.claude/settings.json` → `mcpServers.**cfab-knowledge**` (stale,
  differently-keyed block the `claude mcp` CLI cannot see)

All three are edited with `python3` (JSON-aware), never `sed`, and tolerate
already-absent blocks so re-runs are idempotent. Both config files are backed up
before any edit.

---

## Embedding model

Semantic and hybrid search run the `all-MiniLM-L6-v2` sentence-embedding model
on ONNX Runtime. The model is pinned in the CLI source:

| | |
|---|---|
| Repository | `sentence-transformers/all-MiniLM-L6-v2` |
| Revision | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` |
| Files | `onnx/model.onnx` (placed as `model.onnx`) and `tokenizer.json`, each checked against a pinned size and SHA-256 |
| Licence | Apache-2.0 |

**Lookup order.** The CLI uses the first location that holds both files at
their pinned sizes:

1. `CFAB_MODEL_DIR`, when set and not empty — and then it is the only
   place consulted.
2. `models/all-MiniLM-L6-v2/` inside the installed `cfab_cli` package
   directory, the package side.
3. `$XDG_DATA_HOME/cfab/models/all-MiniLM-L6-v2/` (`~/.local/share` when
   `XDG_DATA_HOME` is unset or empty), the per-user location.

The Hugging Face cache is never consulted, and `cfab search` and
`cfab rebuild` never download anything: with no model, semantic and hybrid
searches degrade to keyword with a reason naming `cfab model fetch`, and a full
rebuild answers `DEPENDENCY_MISSING`.

**Placing it.**

```bash
cfab model fetch                  # download from the pinned revision into the per-user location
cfab model fetch --from DIR       # offline: copy from a directory holding the two files
                                    #   (flat, or the upstream onnx/model.onnx layout)
cfab model fetch --dest DIR       # place into any directory instead
cfab model status [--verify]      # what resolves, and (with --verify) whether the checksums match
```

`fetch` verifies each file before an atomic rename, so a failed or corrupt
download leaves nothing half-written; a second `fetch` over a verified copy
answers `already_present`. An offline machine can instead point
`CFAB_MODEL_DIR` at a copy of the two files.

**Threads.** Embedding uses `min(4, cores)` threads by default. Set
`CFAB_EMBED_THREADS` to raise or lower it; the cap also applies to the
tokenizer and numpy thread pools unless their own variables are set.

**Deploy.** Stage 1 runs `cfab model fetch`. `--check` runs
`cfab model status --verify` and counts a missing or unverified model as
drift. `--uninstall` leaves the model in place and prints where it is.

## cfab setup

`cfab setup` is what Stages 2–4 run; on a machine with the CLI installed it can
also be run by hand. It acts on the invoking account only.

**Store states.** On a fresh account (no store) it creates the branch layout:
`~/.cfab-branches/` with `_shared/`, `_setup/`, `main/` and the registry, and
`~/.cfab` as a link to `main`. A plain `~/.cfab` directory is **migrated**:
the directory itself is renamed to `~/.cfab-branches/main` (one rename, nothing
copied) and `~/.cfab` becomes a link to it. The migration is refused, with
nothing changed and nothing deployed, while a legacy `cfab-mcp` server runs, a
factory run is in flight, an interrupted import is unsettled, or
`~/.cfab-branches` already exists and is in use (holds anything besides
`_shared/`, `_setup/` and the lock file). A `_shared/` that the old deploy script
left beside a plain store is kept: where it already holds `templates/`,
`guides/`, `scripts/` or `CLAUDE.md`, the store's own copy is moved under
`_setup/backups/` instead, and the dry run says so. A layout that a crash left half done is
completed. A store that already has branches is never changed: its registry, its
active branch and every branch's content stay as they are. Any other store is
**unsupported** and setup refuses it with nothing changed: a `~/.cfab` link whose
target is missing or that points at a directory no registry lists, a file, a
plain directory beside a branches root already in use, or a registry that does
not parse or has the wrong shape. `--check` still answers for it, with the
reason.

**Check.** `cfab setup --check` is read-only and takes no lock. It answers
`never_set_up` (no record), `current`, or `drifted`, with one difference per file:
`missing`, `modified`, `outdated` (as recorded, but the payload now differs) or
`obsolete`. It also says whether a migration is pending and what blocks it.

**Remove.** `cfab setup --remove` deletes what the record lists — agents, skill
files, shared files and `DEPLOY.json` — and then the record. It never touches
branch data, the registry, the links, the layout, backups or
the CLI. `--dry-run` predicts the same list.

**Backups.** A file setup is about to replace or remove is copied to
`~/.cfab-branches/_setup/backups/<UTC timestamp>/` first, unless it still holds
what the record says was deployed. Setup never prunes its backups.

**Most recent run wins.** An apply replaces what an earlier run deployed, whatever
payload that run came from — a checkout or an installed package. The record keeps
the payload's origin, commit and digest for information only.

**Back up before a migration.** Setup keeps no copy of the store. To take a real
backup first, run `cfab export --full`.

**Undo a migration by hand.** Remove the link, move the shared entries back into
`main/`, and rename `main/` back:

```bash
rm ~/.cfab
for e in templates guides scripts CLAUDE.md; do
  rm ~/.cfab-branches/main/$e && mv ~/.cfab-branches/_shared/$e ~/.cfab-branches/main/$e
done
mv ~/.cfab-branches/main ~/.cfab
```

## Packaged install

The `cfab-desktop` deb (built by `packaging/build-deb.sh`) carries a frozen
`cfab` with this payload inside it, and links it as `/usr/bin/cfab`.

- **What its install script does.** After electron-builder's default steps, it
  runs `cfab setup` as the account that ran `sudo apt install` (from
  `SUDO_USER`, else `PKEXEC_UID`), with only `HOME`, `USER`, `LOGNAME`, `LANG`
  and a fixed `PATH` (`~/.local/bin`, `~/bin`, the system folders, `/snap/bin`).
  It does not hold for factory runs in flight. When no account can be
  identified it sets nothing up; the desktop app does that at its first launch,
  for that account and for every other one. A failed setup never fails the
  install: one line in the terminal says so.
- **The log.** `/var/log/cfab-desktop-setup.log` gets an entry per install: a
  line with the time, the account and setup's exit status, then setup's readable
  summary indented below it. An install with no account to set up gets one line
  saying so.
- **A leftover pipx CLI.** A checkout deployment leaves a `cfab` in
  `~/.local/bin`, which a terminal finds before `/usr/bin/cfab`. The package
  does not touch it and the app does not use it. Remove it with
  `pipx uninstall cfab-cli`. A machine that once had the retired legacy
  indexer installed by hand may also hold a pipx `cfab-index`; the package
  leaves it too. Remove it with `pipx uninstall cfab-index`.
- **What removal leaves.** `apt remove cfab-desktop` removes the app, the CLI,
  the model and the two links. Every account's store, branches, deployed agents
  and skills, `DEPLOY.json` and the log stay. Run `cfab setup --remove` before
  removing the package to take the deployed files out.

---

## Design guarantees

- **Idempotent.** Re-running is safe: setup writes only what differs, and a second
  run changes nothing, the record included.
- **Coexistence-safe.** Stages 1–4 are additive and may run repeatedly while the
  agent migration is in progress; **Stage 5 fires once, last, and only when the
  gate is clean.** Both the MCP backend and the new CLI stay usable until then.
- **Deregister ≠ uninstall.** Stage 5 removes the MCP *registrations*; the
  `cfab-mcp` *binary* stays installed for non-agent consumers (the cfab-ui
  backend, the `cfab-branch` cache-clear signal).
- **Per-branch `knowledge/`, `planning/`, and `backlogs/` are never clobbered or removed** —
  not by `cfab setup`, not by `--uninstall`. A project's folder in `backlogs/` also holds
  `proposals/`, the comparisons and first fills that wait for the user; no export carries them.
- **`~/.claude/skills` is a shared parent, never ours to delete.** It may
  hold unrelated skills alongside the CFAB ones, so
  `--uninstall` removes only the files the record lists and then each emptied
  skill directory that is a direct child of that parent — never the parent.
- **Edited files are kept.** A deployed file that was edited by hand is copied to
  `_setup/backups/` before setup replaces or removes it; nothing is written
  beside the file.

---

## Verify

```bash
cfab --version                 # installed binary
claude mcp list                  # cfab-mcp gone from the agent path after Stage 5
pipx list                        # cfab-mcp binary still present
ls ~/.claude/skills/             # 8 cfab skill dirs, cfab-hooks + unrelated skills, untouched
ls ~/.claude/skills/cfab-planner  # SKILL.md deployed
./deploy-cfab-agents.sh --check   # no drift
cfab setup --check                # "current"
```

To make `factory_bookkeeping` importable via `python3 -m factory_bookkeeping`
(it ships under `templates/factory/` in the synced scaffold), ensure the
scaffold's factory dir is on `PYTHONPATH`, e.g.:

```bash
export PYTHONPATH="$HOME/.cfab/templates/factory:$PYTHONPATH"
```
