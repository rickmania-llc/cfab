# `findings.json` Schema Reference

**Path:** `~/.cfab/factory/runs/{run_id}/findings.json`
**Writer:** bookkeeping only — `write_findings`, `add_contract_decision`,
`triage_outcomes` and `testing_outcomes`, plus the `outcome` field that
`finalize` (factory-side outcomes) and `record_outcomes` (the reviewer's
calls) set. Each one validates its input and the whole file,
then writes under an advisory lock on `findings.json.lock` with an atomic
rename (`indent=2`, trailing newline). On `ok: false` nothing is written.
QC, triage, the fixer and the checkers return records; they never edit this file.
**Validator:** `python3 -m factory_bookkeeping validate_findings --path PATH`
prints `{ok, errors: [{id, field, message}]}` and exits 0 when valid, 1
when not. The same function backs every write, in every harness.

---

## Top level

| Key | Type | Meaning |
|-----|------|---------|
| `schema_version` | int | `2` for new QC writes; `1` for runs written before project backlogs (preserved by later stages). |
| `run_id` | str | The run id. |
| `written_at` | str | ISO-8601 time of the latest write. |
| `stages` | object | `{qc: <iso>, contract: <iso>\|null, triage: <iso>\|null, testing: <iso>\|null}` — when each stage last wrote. `testing` is absent on files written before the testing phase. |
| `qc` | object | The QC stage record (below). |
| `triage` | object \| null | `null` until triage writes; then `{triage_status, self_check: {ran, reason, agents}}`. A `--stage triage` write records the self-check's agent tallies with `triage_status` null; `triage_outcomes` sets `triage_status`, and records `self_check.ran: false` when no self-check was written. |
| `testing` | object \| null | Absent or `null` until the first fix round writes; then `{self_checks: [{round, ran, reason, agents}], rounds: [{round, cases: [{case, qc_finding, commits}]}]}`. `self_checks` holds each round's fix self-check tallies (`ran: false` with a reason when `testing_outcomes` ran without one); `rounds[].cases` records, per product-bug case the fixer worked on, the existing item that already described the defect (`qc_finding`, an id or `null`) and its fix commits. |
| `items` | list | Every finding, scope item, contract item, check failure and requirement gap (below). |

### `qc`

| Key | Type | Meaning |
|-----|------|---------|
| `qc_status` | str | `clean` / `warnings` / `blockers`, derived by bookkeeping at the QC write and never recomputed. |
| `lens_waves` | int | `1` or `2`: how many sets of four lenses ran. |
| `sweep` | object | `{ran: bool, reason}`; `{ran: false, reason: "no cross_check model configured"}` when no sweep model was set. |
| `agents` | list | One tally per finder: `{agent, kind: lens\|cross_check, wave, reported, merged, real, rejected}`. `merged` counts the merged findings it contributed to; `real` and `rejected` are bookkeeping's count of those findings by checker verdict. |
| `checks` | list | One record per configured check: `{check: lint\|type_check\|unit_tests, status: pass\|fail\|skipped\|crashed, command, new_failures, pre_existing_failures, base_rerun: not_needed\|identical\|differs\|crashed\|not_run}`. |
| `traceability` | list | `{requirement, status: met\|partially_met\|not_addressed, evidence: "path:line", gaps: [str]}` per plan requirement, cross-cutting item and RD decision. `gaps` names every way the change departs from the row; a `met` row has none and any other row has at least one. |

## Items

| Field | Type | Meaning |
|-------|------|---------|
| `id` | str | `F-n`, or `B-n` for a backlog proposal (rule R4). Assigned by bookkeeping in write order from two sequences and never reused within a run. |
| `key` | str | The writer's merge key, stable within its stage: `M-n` merged finding, `S-n` scope item, `P-n` pre-existing check failure, `C-n` contract item, `K-n` new check failure, `G-n` requirement gap. |
| `stage` | str | `qc` / `contract` / `triage` / `testing` — which write created it. |
| `round` | int | Testing-stage items only: the fix round (`1`–`3`) whose self-check raised it. Invalid on every other stage. |
| `kind` | str | `finding` / `scope` / `contract` / `check_failure` / `requirement_gap`. |
| `title` | str | One line. Contract items use exactly `Dispute on {stub_id}`, `Uncovered stub {stub_id}` or `Contract changed after lock`. |
| `location` | object | `{path, line, end_line, symbol?}`; `line` is null for whole-file or non-code items, and `symbol` is the optional function/class/method name. |
| `description` | str | What is wrong and why it matters. |
| `found_by` | list | The finders that reported it (`lens-A`, `lens-B2`, `sweep`, …); `[]` for non-finding kinds. |
| `lens_impact_guess` | str \| null | The highest impact any finder guessed; `null` for non-finding kinds. |
| `check` | object \| null | The checker's record: `{verdict: real\|rejected, origin: new\|pre-existing\|rd-required, impact: critical\|high\|medium\|low, confidence: high\|medium\|low, type?: bug\|fix\|vulnerability, consequence?: str, evidence: [{ref, note} \| {probe, output}], checker}`. Required on findings and on pre-existing check failures, except a finding whose `lens_impact_guess` is `low`, which may go unchecked, and a `known` item, whose `check` is `null`; `null` on scope, contract, requirement-gap and new check-failure items. A rejected finding still records origin and impact as judged for the claim. |
| `known` | object \| absent | Schema version 2, stage `qc` (`finding` or `check_failure`) only: `{item, state: open\|planned\|dismissed, impact, why, evidence, by}`. Identifies an existing backlog item offered for that key in `known-offered.json`. Mutually exclusive with `check` and `compared`. Never stores a backlog `uid`. |
| `compared` | object \| absent | Schema version 2, stage `qc` (`finding` or `check_failure`) only: `{offered: [str], same_as: str\|null, by}`. Records candidates offered in `known-offered.json` when the finding was not marked `known`. Mutually exclusive with `known`. |
| `rule` | str | `R1`–`R8`, `unchecked-low`, `scope-contested`, `scope-accepted`, `contract`, `check-new`, `requirement-gap` or `known` (see Routing). |
| `route` | str | `triage` / `minor` / `backlog` / `decision` / `audit`. |
| `decision_type` | str \| null | `rd-conflict` / `scope` / `contract` / `unresolved` / `backlog` (schema version 1 only for `backlog`). An item is **human-routed** exactly when this is non-null. |
| `routed_from` | str \| null | `triage` once `triage_outcomes` moved an open triage item to an `unresolved` decision; `testing` once `testing_outcomes` did the same to an open testing-stage item (testing-stage items only). |
| `marks` | list | Any of `pre-existing`, `matches-rd`, `accepted-automatically`, `rd-amendment`, `unchecked`, `known`. |
| `qc_advice` | str | Scope items only: QC's advice, `keep` / `remove` / `track`. |
| `touched_by` | list | Scope items only: ids of findings whose location falls inside the scope change's files and hunks. |
| `contract_ref` | object | Contract items only: `{type: dispute\|uncovered\|hash, stub_id}`. |
| `recommendation` | object \| null | Required on every human-routed item, `null` elsewhere (see Recommendations). |
| `if_unfixed` | object \| null | Set on every R2 and R8 item: the confirming checker's recommendation should triage leave it open; promoted to `recommendation` by `triage_outcomes`. On an R8 item it is the checker's `rd-conflict` recommendation to fix. |
| `triage` | object \| null | `null` until `triage_outcomes`; then `{status: fixed\|attempted_unsuccessful\|needs_decision, commits, note}`, plus `rd_departure` (the RD text a fixed item's fix departs from, and how) when triage flagged one. |
| `testing` | object \| null | The fixer's outcome: `{status: fixed\|attempted_unsuccessful\|needs_decision, commits, note, round}`. `null` on a testing-stage item until `testing_outcomes`; absent on earlier items unless the fixer reported fixing them (`also_fixed`), which never changes their route or decision. |
| `outcome` | object \| null | `null`, or `{value, at, by, note}` with `value` in `fixed-by-triage`, `accepted`, `declined`, `deferred`, `filed`, `dismissed`, `auto-decided`, `fixed-in-testing`. `finalize` sets `fixed-by-triage` or `fixed-in-testing` on a routed item triage or the fixer fixed, and in schema version 2 also sets `filed` by `factory` on `route: backlog` items; `record_outcomes` records review's calls. Minor and audit items stay `null`. |

## Routing

Bookkeeping re-derives `rule`, `route`, `decision_type` and `marks` on
every write and rejects input that claims otherwise.

**Checker findings** (kind `finding`, and pre-existing `check_failure`
items that carry a checker record):

| Rule | Verdict | Origin | Impact (v1 / v2) | `route` | `decision_type` (v1 / v2) | `marks` |
|------|---------|--------|------------------|---------|---------------------------|---------|
| R1 | rejected | any | any | audit | — | — |
| R2 | real | new | critical, high, medium | triage | — | — |
| R3 | real | new | low | minor | — | — |
| R4 | real | pre-existing | v1: critical, high · v2: critical, high, medium | backlog (id `B-n`) | v1: backlog · v2: null (no recommendation) | — |
| R5 | real | pre-existing | v1: medium, low · v2: low | minor | — | pre-existing |
| R6 | real | rd-required, unless R8 applies | critical, high, medium | decision | rd-conflict | — |
| R7 | real | rd-required | low | audit | — | matches-rd |
| R8 | real | rd-required, and the checker recommends `fix` at `high` confidence | critical, high | triage | — | rd-amendment |

In schema version 2, R4 covers medium pre-existing problems as well, sets
`decision_type` and `recommendation` to `null` (dropping any recommendation
a checker sent from an older brief), and `finalize` marks them `filed` by
`factory`. In schema version 1, a missing recommendation on an R4 item in
`triage` or `testing` is accepted and stored as `null` so runs in flight
during an upgrade finish cleanly.

R8 sends a severe defect the RD's text asks for to triage when its
checker is confident of the fix; the user then approves amending the
RD. Bookkeeping stores the checker's recommendation as the item's
`if_unfixed` and leaves `recommendation` null. On a stored item the
advice R6 and R8 read is `if_unfixed`, or `recommendation` when that is
null, so an R6 item whose recommendation is `fix` at `high` confidence
is refused as misrouted.

**Other items:**

| Item | Condition | `rule` | Route |
|------|-----------|--------|-------|
| Known problem (`known` set) | stage `qc`, `finding` or `check_failure` (checked first, before `unchecked-low` and `check-new`); item offered in `known-offered.json`, `check` is `null` | `known` | `audit`, marked `known` |
| Finding with no checker record | every finder guessed `low` | `unchecked-low` | `minor`, marked `unchecked` |
| Scope | `qc_advice` is `remove`, or a `real` finding is in `touched_by` | `scope-contested` | `decision`, type `scope` |
| Scope | otherwise (`keep` or `track`, untouched) | `scope-accepted` | `audit`, marked `accepted-automatically` |
| Contract | always | `contract` | `decision`, type `contract` |
| New check failure (`K-n`) | the failure is not on base, or the check crashed without naming a failure and without an identical crash on base (one item, titled `<check>: crashed`) | `check-new` | `triage` |
| Pre-existing check failure (`P-n`) | the identical failure is on base | R1–R7 by its checker | origin `pre-existing`, so v1 sends high and critical, and v2 sends critical, high, and medium to the backlog |
| Requirement gap (`G-n`) | the traceability row is `partially_met` or `not_addressed`; its description lists the row's `gaps` | `requirement-gap` | `triage` |

**After triage** (`triage_outcomes`): every item routed to triage whose
`triage.status` is not `fixed` becomes `route: decision`,
`decision_type: unresolved`, `routed_from: triage`. A finding's
recommendation is its `if_unfixed`; a check failure's or requirement
gap's comes from a fresh `unresolved-checker` record. A fixed R8 item
stays on `triage`; the triage report's decisions section asks the user
to approve the RD amendment it implies. So does any other fixed item
whose `triage.rd_departure` is set: routing adds `rd-amendment` to its
marks, and with no checker advice behind the departure it carries no
recommendation.

## Verdicts

**`qc.qc_status`**, from the stage-qc items, `qc.checks` and
`qc.traceability`, first match wins:

| Condition | `qc_status` |
|-----------|-------------|
| a `critical` finding routed R2 or R8; any traceability row not `met`; any check with `new_failures`, or `crashed` without an identical crash on base | `blockers` |
| a `high` or `medium` finding routed R2 or R8; any `rd-conflict` or `scope` decision | `warnings` |
| otherwise | `clean` |

Backlog proposals, minor items (unchecked ones included), audit items
(including `known` items) and contract decisions never raise it. Nothing
recomputes it after QC. `write_findings --stage qc` keeps the five keys of
`counts_by_route` unchanged and returns `known` beside it; `outcomes` counts
`known` items under `not_routed`. `known-offered.json` lives only in the
run folder and is never mirrored into planning.

**`triage.triage_status`**, over the items routed to triage at any stage
except `testing` (before re-routing): `clean` when there are none or all
are `fixed`, `unresolved` when none is, `partial` otherwise. Testing-stage
items routed to triage are the fixer's, so they never change it.

## Recommendations

```json
{"action": "fix", "priority": "P2", "confidence": "high", "why": "…",
 "alternatives": [{"action": "accept", "means": "…"}, {"action": "defer", "means": "…"}],
 "would_change": "…", "missing_information": "…",
 "evidence": [{"ref": "path:line", "note": "…"}],
 "by": "checker M-3", "by_role": "checker", "source": "factory"}
```

- `action` must be in the decision type's set, and `alternatives` must
  name every other action in that set:

  | Decision type | Actions |
  |---------------|---------|
  | `rd-conflict`, `unresolved`, `contract` | `fix`, `accept`, `defer` |
  | `scope` | `keep`, `remove` |
  | `backlog` | `file`, `dismiss` (and `priority` `P1`/`P2`/`P3` is required) |

  For `unresolved`, the actions mean fix now through review's `fix`,
  accept the risk with a note, or defer to the backlog.
- `why` and at least one `evidence` entry are required. `would_change` is
  required unless `confidence` is `low`, when `missing_information` is
  required instead. `priority` appears on backlog proposals only.
- **No stake, no recommendation.** Only these roles may recommend:

  | Decision type | `by_role` |
  |---------------|-----------|
  | `rd-conflict`, `backlog` | `checker` |
  | `scope` | `scope-checker` |
  | `contract` | `contract-checker` |
  | `unresolved`, kind `finding` | `checker` (promoted from `if_unfixed`) |
  | `unresolved`, kind `check_failure` or `requirement_gap` | `unresolved-checker` |

  Triage, the fixer, Execute and the QC lead never write one.

## Stage inputs

Every spawned agent ends its answer with exactly one fenced `json` block.
The writing agent assembles a stage input from those records and hands it
to bookkeeping by path.

- **Checker record:** `{key, verdict, origin, impact, confidence, type?, consequence?, evidence, recommendation, if_unfixed}`.
  `recommendation` is written when the record routes R6 or R8 (and R4 in
  schema version 1; in schema version 2 R4 takes no recommendation),
  `if_unfixed` exactly when it routes R2; `by` is the checker's own
  description and `by_role` is `checker`. One checker rules on all of a
  run's pre-existing failures and answers `{"records": [...]}`, one
  record per `P-n`.
- **QC stage input** (`write_findings --stage qc --input PATH`):

  ```json
  {"lens_waves": 1, "sweep": {"ran": false, "reason": "no cross_check model configured"},
   "agents": [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 6}],
   "merged": [{"key": "M-1", "title": "…", "location": {"path": "…", "line": 1, "end_line": 1}, "description": "…",
               "found_by": ["lens-A"], "lens_impact_guess": "high", "check": {"verdict": "real", "…": "…"}}],
   "scope": [{"key": "S-1", "title": "…", "location": {}, "qc_advice": "keep", "touched_by": ["M-4"], "recommendation": null}],
   "checks": [{"check": "unit_tests", "status": "fail", "command": "…", "new_failures": ["…"], "base_rerun": "differs",
               "pre_existing": [{"key": "P-1", "failure": "…", "check": {"key": "P-1", "verdict": "real", "…": "…"}}]}],
   "traceability": [{"requirement": "1", "status": "met", "evidence": "path:line", "gaps": []}]}
  ```

  A merged finding every finder guessed `low` may carry `"check": null`;
  any other merged finding needs its checker record.

  `touched_by` uses merge keys, which bookkeeping maps to ids. Bookkeeping
  turns each new failure into a `K-n` item, a blocking crash that names no
  failure into one `K-n` item, and each requirement that is not `met` into a
  `G-n` item. A `fail` check with no new failure is refused unless its base
  rerun is `identical` and it names its pre-existing failures. A second
  `--stage qc` write replaces the whole file.
- **Triage stage input** (`write_findings --stage triage --input PATH`):
  the self-check's `agents` and `merged`, plus `checks` holding final
  configured-check failures that are not already items. Each write replaces
  every triage-stage item; QC and contract items are untouched.
- **Contract checker record** (`add_contract_decision --input PATH`):
  `{key, type, stub_id, title, description, location, recommendation}`;
  upserted by key.
- **`triage_outcomes` input:**
  `{"items": [{"id", "status", "commits", "note"}], "unresolved_recommendations": [{"id", "recommendation"}]}`.
- **Testing stage input** (`write_findings --stage testing --round N --input PATH`):
  the triage stage input's shape — the fix self-check's `agents` and
  `merged`, plus `checks` holding configured-check failures. Items are
  routed by the same rules (R1–R8, `unchecked-low`); `route: triage` means
  the fixer fixes it in this round. Each write replaces only the
  stage-`testing` items of round N and upserts that round's
  `testing.self_checks` entry; every other item is untouched. A testing
  write without `--round 1|2|3` writes nothing.
- **`testing_outcomes --round N` input:**
  `{"items": [{"id", "status", "commits", "note"}], "also_fixed": [{"id", "commits", "note"}],
  "cases": [{"case", "qc_finding", "commits"}], "unresolved_recommendations": [{"id", "recommendation"}]}`.
  `items` may name only round-N items routed to the fixer; any other id
  is refused. Each of them gets its `testing` outcome (an unreported one
  is `needs_decision`); open ones become `route: decision`,
  `decision_type: unresolved`, `routed_from: testing`, a finding taking its
  `if_unfixed` and a check failure needing an `unresolved-checker`
  recommendation. `also_fixed` names earlier-stage items the round's
  commits fixed. Case ids are recorded as `M-{int}`.
- **Render:** `render_findings --section testing-self-check --round N`
  prints round N's fix self-check in the triage self-check format, plus
  its agents; without `--round` it prints every recorded round.
