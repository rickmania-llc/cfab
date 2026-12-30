# `run-state.json` Schema Reference

**Path:** `~/.cfab/factory/runs/{run_id}/run-state.json`
**Writer:** bookkeeping (`python3 -m factory_bookkeeping`) — UI-launched
runs are written by `FactoryManager._save_run_state` and the two writers
MUST stay byte-compatible.
**Encoding:** UTF-8, `json.dumps(data, indent=2)` — **no trailing newline.**
**Atomicity:** Always written via `tmp` file + `os.replace` so a concurrent
reader sees either the previous file or the new one — never a torn write.

---

## Required (UI-compatible) fields

| Key | Type | Required | Notes |
|-----|------|----------|-------|
| `run_id` | str (UUID) | yes | Stable identifier; used as directory name. |
| `status` | str | yes | One of `"pending" / "running" / "completed" / "failed" / "cancelled"`. The CLI orchestrator under Recipe A only writes terminal values (`completed` / `failed` / `cancelled`); see [Recipe A](#recipe-a). |
| `phase` | str | yes | One of the PHASES whitelist values (see `project-json-contract.md`). |
| `model` | str \| null | yes | The model identifier the orchestrator ran with (`default` = inherit the session model), or null. |
| `project_name` | str | yes | Project slug. |
| `project_root` | str | yes | Absolute path to the canonical git repo. |
| `worktree_path` | str | yes | Absolute path to the worktree (`~/.cfab/trees/{project}-{run_id_short}`). |
| `plan_path` | str | yes | Absolute path to the implementation plan `.md`. |
| `base_branch` | str | yes | Source branch (e.g. `main`). |
| `dev_branch` | str | yes | Dev branch (e.g. `dev-feature-x`). |
| `started_at` | str (ISO-8601) | yes | UTC timestamp at run creation. |
| `completed_at` | str \| null | yes | UTC timestamp at terminal status; null before. |
| `total_cost_usd` | number | yes | The run's cost, computed at the terminal write from captured usage and the install-local price table: always `round(sum of phase_timings[*].cost_usd, 6)`. `0.0` when nothing was captured (unless a caller passed the legacy `--total-cost-usd`). |
| `pid` | int \| null | yes | Orchestrator process id (`os.getpid()`). |
| `last_seq` | int | yes | Most recent event-buffer sequence number observed. |

## Optional (read by UI when present)

| Key | Type | Notes |
|-----|------|-------|
| `qc_status` | str \| null | `"clean" / "warnings" / "blockers" / null`. |
| `triage_status` | str \| null | `"clean" / "partial" / "unresolved" / null`. |
| `phase_timings` | object | `{ "<phase key>": {started_at, elapsed_ms, cost_usd}, ... }`. Keys are the phase keys `init`, `executing`, `qc`, `triaging`, `stub_author` — never agent names — with one entry per phase that recorded usage. `elapsed_ms` is the summed active time of that phase's agents; `cost_usd` is rounded to 6 decimals. An empty capture leaves it `{}`. |

## CLI-specific fields (FRD live-visibility companion)

| Key | Type | Notes |
|-----|------|-------|
| `source` | str | `"cli"` for CLI-launched runs. **Drives the UI watcher and CLI badge.** Omit (or set null) for UI-launched runs. |
| `last_heartbeat_at` | str (ISO-8601) | Refreshed every ~10s by the orchestrator's heartbeat loop during long phases. |

## Additive fields

Appended after the fields above and never renamed. Bootstrap writes
`requirements`, its own labels and `artifacts` in the order below; every
other additive key is appended when it is first written, through
bookkeeping's patch path or its terminal merge — so every terminal write
(`post_triage`, `fail`, `cancel`) carries them forward. All values are
JSON-native. Readers must tolerate their absence (older runs, and every
run of the earlier pipeline).

| Key | Type | Written by | Notes |
|-----|------|------------|-------|
| `requirements` | list[object] | every phase write | Per-requirement checkpoints parsed from `progress.md`: `{id, title, status}` with `status` in `pending / in_progress / complete / failed`. `[]` until `progress.md` parses. |
| `pipeline_version` | str | `bootstrap` | `"v2"` for every run this pipeline starts. Absent means an earlier pipeline. |
| `deploy_commit` | str \| null | `bootstrap` | `commit` from `DEPLOY.json` beside the bookkeeping package (`templates/factory/DEPLOY.json`), with `-dirty` appended when its `dirty` is true. `null` when the file is absent or unusable, as in a source checkout. |
| `epic_slug`, `feature_slug`, `rd_slug` | str \| null | `bootstrap` | The planning slugs the orchestrator resolved; `null` when not passed. |
| `models` | object | `bootstrap --client --config` | `{client, config, config_found, tiers: {primary, lens, verify, cross_check}, lens_waves, cross_check_enabled, effort: {init, stub_author, execute, qc, triage, contract_checker, tester, fixer}, testing: {parallel_cases}}` (an effort is a level or `null`, inherit; `parallel_cases` is 1 to 4) — the `resolve_models` result without `ok`, `warnings` or `errors`. Absent when bootstrap ran without `--client`. |
| `artifacts` | object | every run-state write | Every top-level run file with its kind (see below). |
| `test_contract` | object | `contract_status`, `lock_contract` | The run's test contract (see below). |
| `contract_gate` | object | `contract_gate` | The exit gate's latest result (see below). |
| `usage` | object | terminal writes | Token usage recorded at the terminal write (see below). |
| `qc_verdict_mismatch` | object \| null | `post_qc`, first on a mismatch | `{"report": <the qc-report.md verdict>, "findings": <findings.json qc.qc_status>}`; `null` once a later `post_qc` finds them agreeing. Absent if they never disagreed. Diagnostic only; neither file is edited. |
| `session` | object \| absent | `bootstrap` | `{id, agent, conversation_id}` of the agent session that started the run, taken from the environment alone. `id` is `CFAB_SESSION_ID`, 16 hexadecimal characters, and only there for a session that CFAB holds. `agent` is `claude` or `agy`, and `conversation_id` that agent's own name for the conversation; both are missing when no agent named one. The field is absent when the environment names no session. |
| `test_track` | object \| absent | `bootstrap --test-track` | `{id, label, values}` of the track chosen at launch. The run holds it until its status is terminal. |
| `test_status` | str \| absent | `bootstrap --test-status`, `test_pause --clear skip`, `testing_state --test-status not_run`, `finalize` | `pass` / `fixed` / `failing` / `not_run` / `n/a`. Absent means no verdict: every run recorded before the testing phase, and every run of the earlier pipeline. |
| `test_status_reason` | str \| null | the same writers | `not configured`, `invalid test config`, `disabled in test config`, `no e2e instructions`, `skipped at launch`, `skipped at an environment pause`, `e2e.md missing`, `no runnable case`, `locked cases not run at <stage>: M-n, …`, `test agent failed at <stage>: <message>`, or null. |
| `testing` | object | the testing-phase commands | Testing-phase progress (see below). |
| `testing_pause` | object \| null | `test_pause` | The open environment pause (see below); `null` once cleared. |

### `testing`

| Field | Type | Meaning |
|-------|------|---------|
| `status` | str | `pending` / `running` / `done`. |
| `stage` | str \| null | The current testing stage (values below). |
| `step` | str \| null | The step within the stage (values below). Recorded before the step starts, so `resume` continues from it. |
| `rounds_used` | int | Fix rounds run so far (at most three). |
| `last_deploy_head` | str \| null | The dev-branch commit last deployed; the final pass redeploys only when HEAD moved. |
| `placed_files` | list[str] | Listed-file destinations currently placed in the worktree. Destinations only, never contents. |
| `e2e_lock` | object \| null | `{sha256, locked_at, cases: {"M-1": {hash, priority, requirements, human_only, obsolete, isolation}}}`, recorded before `e2e.md` is made read-only and never re-locked. |
| `pauses` | list[object] | Every cleared pause: the pause record plus `cleared_at` and `action` (`resume` / `skip` / `cancel`). |
| `started_at`, `ended_at` | str \| null | ISO-8601 UTC. |

- `testing.stage` is `initial` | `round-1` | `round-2` | `round-3` | `final` | `end`.
- `testing.step` is `lock` | `files` | `build` | `deploy` | `readiness` | `reach` | `cases` | `fix` | `remove_files` | `finalize` | `done`.

### `testing_pause`

| Field | Type | Meaning |
|-------|------|---------|
| `step` | str | The environment step that failed twice: `files` / `build` / `deploy` / `readiness` / `reach`. |
| `stage` | str | The testing stage it failed in. |
| `reason` | str | One line. |
| `error` | str | What failed. Names listed files by destination path only. |
| `tried` | str | What the retry did. |
| `check` | str | What the user should check. Names listed files by destination path only. |
| `paused_at` | str | ISO-8601 UTC. |

A paused run keeps `status: running` and `phase: testing` and holds its
track. Readers recognise it from `testing_pause != null`, never from its
status or the heartbeat age: the waiting session writes no heartbeat.

### `test_contract`

| Field | Type | Meaning |
|-------|------|---------|
| `status` | str \| null | `locked` / `not_applicable` / `unavailable`; `null` after one failed lock attempt, while a retry is still allowed. |
| `reason` | str \| null | `null` when locked; else `no_unit_test_plan` / `no_unit_tests_declared` / `rd_unreadable` / `missing` / `no_marker` / `no_stubs`. `no_unit_tests_declared` means the RD's Unit Test Plan says no unit tests are written (the sentence or `<!-- unit_tests: none -->`, outside fenced blocks, with no scenarios or coverage-policy subheading), so the stub author is skipped. |
| `sha256` | str \| null | Hex digest of the contract's bytes at lock. Never replaced once recorded. |
| `stub_count` | int | Distinct stub ids parsed. |
| `marker_stub_count` | int \| null | The number in the completion marker. |
| `stub_ids` | list[str] | The locked id set, in file order — what the exit gate checks against. |
| `category_counts` | object | Count per category token (`happy_path`, `edge`, `error_path`, `must_not_happen`). |
| `duplicate_ids` | list[str] | Ids that appeared more than once. |
| `author_attempts` | int | Failed lock attempts so far (the second marks the contract `unavailable`). |
| `locked_at` | str \| null | ISO-8601 UTC. |

### `contract_gate`

| Field | Type | Meaning |
|-------|------|---------|
| `result` | str | `pass` / `missing` / `violation` / `not_applicable` / `skipped` / `error`, in that precedence from `error` down. |
| `reason` | str \| null | e.g. `no_unit_test_plan`, `no_unit_tests_declared`, `contract_unavailable`, `worktree_missing`, or an exception class name. |
| `hash_ok` | bool \| null | Whether the contract still hashes to the locked value; `null` when nothing was locked. |
| `covered` | list[str] | Locked ids found as a tag in a test name added on the dev branch. |
| `disputed` | list[str] | Locked ids with a `Dispute` bullet in `progress.md` (may overlap `covered`). |
| `missing` | list[str] | Locked ids in neither list — recorded even when `result` is `violation`. |
| `scan_scope` | str | `added_lines` / `worktree` (fallback scan) / `none`. |
| `attempt` | int | `1`, or `2` after the one re-dispatch. |
| `redispatched` | bool | `true` once the gate has authorised its single Execute re-dispatch. |
| `first_checked_at`, `checked_at` | str | ISO-8601 UTC. |

### `usage`

| Field | Type | Meaning |
|-------|------|---------|
| `adapter` | str | The client id passed as `--client`, or `none`. |
| `status` | str | `captured` / `empty`. |
| `reason` | str \| null | `no_client` / `no_adapter` / `no_transcripts` / `adapter_error` / `deadline_exceeded`. |
| `pricing` | str | `priced` / `partial` / `unpriced`. |
| `pricing_reason` | str \| null | `no_config` / `no_price_table` / `unpriced_models`. |
| `unpriced_models` | list[str] | Model identifiers with usage and no complete price entry. |
| `totals` | TokenCounts | The whole run. |
| `by_phase` | object | Phase key → TokenCounts. |
| `by_role` | object | Role (`orchestrator`, `stub_author`, `lens`, `skeptic`, `traceability`, `checker`, `cross_check`, `tester`, `fixer`, `case_agent`, `test_checker`, `main_session`, `other`) → TokenCounts. `skeptic` appears only on runs of the earlier pipeline. |

`TokenCounts` is `{input, cache_write, cache_write_long, cache_read, output, calls}`, all integers.
Per-model rows are not stored here; they are in `run-metrics.json`, beside
this file, so a run captured without prices can be priced later.

### `artifacts`

Rebuilt from a listing of the run dir's top-level regular files on every
write (`write_run_state`, `update_run_state`, `finalize_run_state`), so it
fills in as files appear and drops files that were removed. `*.tmp` and
`*.lock` files and subdirectories are left out, except the evidence folder (below). The value replaces an
existing `artifacts` key in place, or is appended when the key is absent.

```json
"artifacts": {
  "qc-report.md":  {"path": "qc-report.md",  "kind": "qc_report"},
  "findings.json": {"path": "findings.json", "kind": "findings"}
}
```

`path` is relative to the run dir. Entries follow the table order below,
then any other file by name.

| File | `kind` |
|------|--------|
| `run-state.json` | `run_state` |
| `project.json` | `project` |
| `progress.md` | `progress` |
| `test-contract.md` | `test_contract` |
| `qc-report.md` | `qc_report` |
| `findings.json` | `findings` |
| `triage-report.md` | `triage_report` |
| `triage-state.md` | `triage_state` |
| `e2e.md` | `manual_tests` |
| `DIFF.md` | `diff_markdown` |
| `diff.html` | `diff_html` |
| `run-metrics.json` | `run_metrics` |
| `e2e-results.json` | `e2e_results` |
| `test-report.md` | `test_report` |
| `review-checklist.md` | `review_checklist` |
| `review-reruns.json` | `review_reruns` |
| `backlog-handoff.md` | `backlog_handoff` |
| `evidence/` | `evidence_dir` |
| `evidence/index.json` | `evidence_index` |
| anything else (such as `known-offered.json`, written by `cfab backlog known` and never mirrored into planning) | `other` |

The two evidence entries appear only when `evidence/` is a directory, and
always together, even before the index is written. Files inside
`evidence/` are listed by `evidence/index.json`, never by this map.

---

## Recipe A

> Write the run-state.json with a terminal `status` value ONCE at process
> exit. Never persist `status="running"` to disk. Live UI visibility comes
> from `last_heartbeat_at` updates plus the `phase` field, not from
> transient status flips.

The bookkeeping package has ONE narrow exception: at `bootstrap` time the
package writes a transient `status="running"` row so the filesystem
watcher can detect the run within ~3s. The orchestrator MUST replace it
with a terminal value before exit (via `post_triage`, `fail`, or `cancel`).

---

## Format invariants

1. **No trailing newline.** `json.dumps(data, indent=2)` only.
2. **No `default=str` quirks.** All values are JSON-native types — no
   `Path` / `datetime` objects.
3. **Field order is stable.** Bookkeeping always writes keys in the order
   above so `git diff` between runs is meaningful. New keys are appended
   after the existing ones; a terminal write keeps every existing key, in
   place, including keys it does not know.
4. **Atomic rename.** Writers go to `run-state.json.tmp` then
   `os.replace`.
5. **One lock per write.** Every writer holds an advisory lock on the
   sidecar `run-state.json.lock` across its read-modify-write, acquired
   once per call. A lock timeout logs a warning and writes anyway.
