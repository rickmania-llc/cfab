# `project.json` Contract Reference

**Path:** `~/.cfab/factory/runs/{run_id}/project.json`
**Writer:** bookkeeping (`python3 -m factory_bookkeeping`).
**Encoding:** UTF-8, `json.dumps(data, indent=2)` — **no trailing newline.**
**Atomicity:** Always written via `tmp` file + `os.replace`.

> **Migration note.** Runs created before the v2 schema use
> `{worktree}/.factory/project.json` (schemaVersion absent). `migrate_run`,
> the only migration path for these pre-relocation runs, has been retired
> (execution-gateway-surface R5) — any such run is orphaned and
> unrecoverable. Discard it and start a new run.

> **Drift callout.** The PHASES whitelist below restates
> `factory_bookkeeping/phases.py:PHASES`. Any change to PHASES MUST land in
> both files in a single PR.

---

## PHASES whitelist

```
["initialized", "executing", "qc", "triaging", "testing", "complete"]
```

| Phase | Meaning |
|-------|---------|
| `initialized` | Fresh worktree; project.json + initial commit done. Ready for Execute. |
| `executing` | Execute sub-agent is implementing requirements on `dev_branch`. |
| `qc` | QC sub-agent is running read-only inspection. |
| `triaging` | Triage sub-agent is running the bounded fix-test loop. |
| `testing` | The e2e testing phase after triage: the tester, fix rounds and any environment pause. A paused run stays in this phase with status `running`. |
| `complete` | Terminal phase — pipeline has finished (regardless of qcStatus/triageStatus). |

The bookkeeping module rejects any value outside this list via
`phases.InvalidPhaseError`.

---

## Fields (camelCase)

| Key | Type | Required | Notes |
|-----|------|----------|-------|
| `schemaVersion` | int | yes | Always `2` for new runs. Readers raise `SchemaVersionMismatch` if absent or `!= 2`. |
| `runId` | str | yes | UUID of the run — duplicates the parent directory name for self-validation. |
| `projectName` | str | yes | Project slug. |
| `projectRoot` | str | yes | Absolute path to the canonical repo. |
| `worktreePath` | str | yes | Absolute path to the worktree (run-dir → worktree bridge used at resume time). |
| `planPath` | str | yes | Absolute path to the implementation plan `.md`. |
| `baseBranch` | str | yes | Source branch (e.g. `main`). |
| `devBranch` | str | yes | Dev branch (e.g. `dev-feature-x`). |
| `phase` | str | yes | One of the PHASES values. |
| `requirementCount` | int | yes | Total number of requirements in the plan. Set during Init. |
| `rdPath` | str \| absent | optional | Absolute path to the RD `.md` (v2 plans). |
| `qcStatus` | str \| absent | optional | `"clean" / "warnings" / "blockers"` once QC has run. |
| `triageStatus` | str \| absent | optional | `"clean" / "partial" / "unresolved"` once Triage has run. |
| `updatedAt` | str | yes | `datetime.now().isoformat()` — **local time, no `Z` suffix** for byte parity with the UI writer. |

---

## Format invariants

1. **camelCase keys only.** This file is the one place in the contract
   surface that uses camelCase — `feature.json` and `run-state.json` use
   snake_case.
2. **Local-time `updatedAt`.** The UI writer (`ProjectState.to_dict`)
   uses `datetime.now().isoformat()` — no UTC, no `Z` suffix. The
   bookkeeping package matches this exactly.
3. **No trailing newline.** Same rule as `run-state.json`.
4. **Phase rewrites use `advance_phase`.** Direct writes that bypass
   `phases.validate_phase` may corrupt the file with an unrecognized
   value — call the helper.

---

## Read path

The UI's `FactoryManager._reconcile_run()` loads project.json via
`ProjectState.load(run_id)` — reading from
`~/.cfab/factory/runs/{run_id}/project.json` — to check the recorded
phase during startup recovery. If `phase == "complete"`, the run is
admitted as `completed` regardless of any stale `status="running"` in
run-state.json. CLI bookkeeping must therefore keep project.json's
`phase` field accurate at every transition.

Readers raise `SchemaVersionMismatch` if `schemaVersion != 2`. Legacy v1
runs (formerly at `{worktree}/.factory/project.json`) have no upgrade
path — `migrate_run` has been retired; such runs are orphaned.
