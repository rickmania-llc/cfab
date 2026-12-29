# Testing-Phase Schema Reference

The testing phase runs after triage: `e2e.md` is locked, the listed files are
placed, the tester builds, deploys and runs every case by following the
project's test-config instructions, product bugs go to the fixer for up to
three rounds, and `finalize` derives the run's test verdict.

**Writer:** bookkeeping only. The tester, the fixer, the test checkers, the
orchestrator and review hand records to bookkeeping commands; none of them
edits these files. Every write holds the file's own advisory lock
(`e2e-results.json.lock`, or `review-reruns.json.lock`, which a review
write takes after `e2e-results.json.lock` because it reads that file too)
and replaces the file atomically (`indent=2`, trailing newline). On
`ok: false` nothing is written.
**Validator:** `python3 -m factory_bookkeeping validate_test_results --path PATH`
prints `{ok, errors: [{id, field, message}]}` and exits 0 when valid, 1 when
not. It reads either file below (a document with `reruns` is a
`review-reruns.json`). Evidence paths resolve against the folder holding the
file. The same function backs every write, in every harness.

---

## `e2e.md`: the Human-only and Isolation lines, and the lock

A case runs from `### Test Case M-n` to the next `##`/`###` heading. The
heading and `reports.count_manual_tests` are unchanged. A case may carry,
after `Expected Result`:

```markdown
- **Human-only:** yes (<reason>)
```

The parser also accepts the line without the bullet or the bold.

Triage marks every case with the way it may run, between `Destructive` and
`Steps`:

```markdown
- **Isolation:** shared
- **Isolation:** exclusive — changes the licence
```

Only the bullet's first line counts. It reads as `shared` when the text is
`shared` alone, or `shared` followed by one of `—`, `–`, `:`, `(`, `.`, `,`
or `;` (a space before it is allowed) or by a space and `-`, in any letter
case. Everything else, a missing bullet included, is `exclusive`. The mark is
not part of the case's hash.

The file also has a `## Test Environment` section before the cases and a
`## Coverage` table after them, and a case may carry `Covers`, `Environment`,
`Destructive` and `Cleanup` bullets. They guide the tester and the reviewer;
the parser ignores them and the lock does not hash them.

`lock_e2e` records `testing.e2e_lock` in run-state first and makes the file
read-only second; it never re-locks:

| Key | Meaning |
|-----|---------|
| `sha256` | sha256 of the whole file at the lock. |
| `locked_at` | ISO-8601 time of the lock. |
| `cases` | `{"M-1": {hash, priority, requirements, human_only, obsolete, isolation}}`. `hash` is sha256 over the normalised steps, expected result and Human-only line. `isolation` is `shared` or `exclusive`; a lock recorded without it reads as `exclusive`. |

`e2e_lock_status` (and every results write) compares the file with the lock:
`{intact, changed: [M-n], added: [M-n], removed: [M-n]}`. A changed, added or
removed case is a lock violation; a violating case reported `pass` is stored
as `fail`.

Case ids are canonical everywhere: `M-001` and `M-1` both mean `M-1`, and
every input naming a case (tester results, `rerun_set --fixed`, sign-off
waivers, evidence folder names) is normalised the same way.

---

## `e2e-results.json`

**Path:** `{factory_dir}/e2e-results.json`. Runs whose verdict is `n/a`
have no file. Every key below is present.

| Key | Type | Meaning |
|-----|------|---------|
| `schema_version` | int | Always `1`. |
| `run_id` | str | The run. |
| `written_at` | str | ISO-8601 time of the latest write. |
| `track` | object \| null | `{id, label, values}` of the run's track (run-state `test_track`). |
| `status` | str \| null | `null` until `finalize` sets the verdict: `pass`, `fixed`, `failing` or `not_run`. |
| `status_reason` | str \| null | The verdict's reason, e.g. `no runnable case`; else `null`. |
| `lock` | object | `{sha256, intact, violations: [{case, change: changed\|added\|removed}]}`. `intact` is `null` when nothing was locked. A violation once seen stays listed. |
| `test_paths` | list | Every path the tester declared for the specs it may commit (union over writes). |
| `passes` | list | One per results write that reported cases: `{pass, stage, kind: full\|targeted, cases: [M-n], head, deployed, started_at, ended_at, replayed, driven, max_parallel, not_repeated}`. `replayed` and `driven` count the write's cases by `method`, `max_parallel` is the most cases driven at once, and `not_repeated` lists the cases that failed in a batch and passed alone. An older entry lacks the last four. |
| `rounds` | list | One per fix round: `{round, fix_commits: [sha], targeted: [M-n], progress, case_findings: {"M-n": "F-n"\|null}, commit_violations: [{commit, subject, role: fixer, paths}]}`. The round's results write sets `targeted` and `progress`; `testing_outcomes` replaces `fix_commits`, `case_findings` and `commit_violations` (fixer commits that touched a declared test path, recorded never refused). |
| `cases` | list | One per case that has a result (below). |
| `items` | list | Human-routed `T-n` items (below). |
| `counts` | object | `{pass, fixed, fail, flaky, deferred, human_only, obsolete}`. `pass` excludes the cases that passed after a fix round, which `fixed` counts. |
| `commit_violations` | list | Tester commits that changed files outside `test_paths`: `{commit, subject, role: tester, paths}`. Recorded, never refused. |
| `outside_cases` | list | Product problems the tester saw that no case checks: `{title, description, case, evidence, stage}`, where `case` is the case being run when it was seen (or `null`) and `stage` the stage it was first reported at. One entry per title: a later report updates its description and adds its evidence. Evidence sits in a case's folder, so it is indexed and mirrored. Never a case result; it starts no fix round. Absent on files written before it existed. |

### `cases[]`

| Key | Type | Meaning |
|-----|------|---------|
| `id` | str | `M-n`. |
| `title`, `requirements`, `priority`, `human_only`, `obsolete` | | From the locked `e2e.md`. |
| `result` | str | `pass`, `fail`, `deferred`, `human-only`, `flaky`, `obsolete` or `not-run`. |
| `failure_class` | str \| null | `product-bug`, `test-problem`, `disputed-expectation`, `flaky` or `cannot-run`. An environment problem is never a case result: it pauses the run. |
| `fixed_in_round` | int \| null | The fix round whose commit closed the case. |
| `observed` | str \| null | What the tester saw. Secrets are left out. |
| `evidence` | list | Relative paths under `evidence/`. A case that ran (`pass`, `fail`, `flaky`) needs at least one screenshot (`.png`); one that did not run needs none. |
| `method` | str \| null | `replay` when a checked spec produced the result, `manual` when someone drove the case. `null` for a case that did not run (`pass`, `fail` and `flaky` ran), and absent on files written before it existed. |
| `spec` | object \| null | The case's spec and its check, or why it has none (below). A write that carries no `spec` keeps the stored one. Absent on files written before it existed. |
| `deferred` | object \| null | `{reason, human_action}`; required when the result is `deferred`. |
| `test_repair` | object \| null | `{note, commits, check: {verdict: confirmed\|rejected, by, why}}`. |
| `item` | str \| null | The case's `T-n` item. |
| `history` | list | Earlier results, oldest first: `{pass, result, failure_class, observed, evidence, method}`. |

### `cases[].spec`

A spec is a script of one case, `{factory_dir}/specs/M-n.<extension>`, that a
later pass can replay in place of driving the case. `specs/` stays in the run
dir: it is not mirrored.

```json
{"path": "specs/M-4.spec.ts", "look": ["the chart matches the base build"],
 "check": {"verdict": "confirmed", "by": "test checker spec M-4", "why": "…", "sha256": "<64 hex>"}}
```

`path` is exactly `specs/<case id>.<extension>`. `look` lists the expected
results only a person or a model can judge from the screenshot; it is
required with a path, `[]` when there is none. `check` holds the checker's
verdict (`confirmed` or `rejected`) and the sha256 of the file it read. A
case without a spec records the reason instead:
`{"path": null, "reason": "a person has to listen to the audio"}`.

A spec is **usable** when its check is `confirmed` and the file exists, is
not a link and still has the recorded sha256. A `confirmed` spec check never
closes a failing case; only a `test_repair` or a fix commit does.

### `items[]`

`{id: "T-n", kind, case, title, description, recommendation, outcome}`.
Bookkeeping assigns `T-n` in write order; an item reported again for the same
kind and case keeps its id.

| `kind` | Actions | Allowed `by_role` |
|--------|---------|-------------------|
| `expectation-dispute` | `fix`, `amend`, `defer` | `dispute-checker` |
| `failing-case` | `fix`, `waive`, `defer` | `failing-case-checker` |

The recommendation follows `findings.json`'s rule exactly (one shared
validator): `action`, `confidence`, `why`, `alternatives` covering every
other action, `would_change` (or `missing_information` at low confidence),
`evidence`, `by`, `by_role` and `source: factory`. The tester, the fixer and
the orchestrator never write one. `outcome` stays `null`: review-time
outcomes of `T-n` items go to run metrics only.

### Closing a case

Any result other than `fail` for a case whose previous result was `fail` —
`pass`, but also `flaky`, `deferred`, `not-run`, `human-only` or `obsolete` —
is accepted only when a fix round's commit landed after that failure (a `pass`
then sets the case's `fixed_in_round`) or the result carries a `test_repair`
whose check is `confirmed`. Anything else is refused as `unjustified_close`
and nothing is written. A round makes `progress` when a case that failed as a
`product-bug` before the round passes in it.

Every write is also refused, with nothing written, when:

- it names a case that is in neither the locked `e2e.md` nor today's
  (`unknown_case`), in `cases` or in `items`;
- an `obsolete` or `human-only` result names a case the lock does not mark
  that way (`flag_mismatch`);
- it is a `kind: full` pass at `initial` or `final` that leaves out a locked
  case that is not obsolete (`incomplete_pass`).

A replay may only be a pass, so a write is refused, in a phase and with
`--review` alike, when a reported case has:

| Refused when | Message starts with |
|---|---|
| `method: replay` with a result other than `pass` | `replay_not_pass` |
| `method: replay` with an empty `observed` | `replay_unobserved` |
| `method: replay` and no `.png` from the case's own folder whose name carries this write's prefix (`p{pass}` or `r{rerun}`) | `stale_evidence` |
| `method: replay` and no usable spec, counting a `spec` in the same input | `unchecked_spec` |
| a `spec` whose check is `confirmed` and whose file is missing, is a link or has another sha256 | `unchecked_spec` |

These rules look at new input only. A stored result stays valid when its spec
changes or is removed later. A replayed case whose text changed after the
lock is stored as `fail` with `method: replay`.

`finalize` lists a locked, non-obsolete case that never got a result as
`not-run` with `observed` "never reported by the tester", so it shows in the
report. A run whose deciding pass skipped a locked case cannot end `pass` or
`fixed`: when the `final` stage ran (or any fix round did, which calls for
it), every locked case that is not obsolete must appear in a `final` pass,
otherwise in an `initial` one. A missing one makes the verdict `not_run`
with the reason "locked cases not run at <stage>: M-n, …". A `kind`-less
`initial` or `final` write that leaves a locked case out is stored as a
`targeted` pass.

`rerun_set --run-id ID --fixed CSV` prints `{ok, fixed, ignored, cases}`: the
cases a round reruns — every case currently `fail`, every case sharing a
requirement with a fixed case, and every P0 case — in P0/P1/P2 order, then by
case number, leaving out human-only and obsolete cases. It writes nothing.

### What a pass replays and drives (`pass_plan`)

```bash
python3 -m factory_bookkeeping pass_plan --run-id ID --stage STAGE --cases all|M-1,M-4 [--parallel N] [--replay-failed CSV] [--review]
```

Reads the lock, `e2e-results.json`, `specs/` and, with `--review`,
`review-reruns.json`. It writes nothing, takes no lock and exits 0. `STAGE` is
any testing stage except `end`; `--parallel` is 1 to 4, default 1.

```json
{"ok": true, "command": "pass_plan", "run_id": "…", "stage": "round-1", "prefix": "p2", "parallel": 3,
 "replay": ["M-1", "M-3"], "look": {"M-3": ["the list shows the new row"]}, "check_screenshots": ["M-3"],
 "batches": [["M-2", "M-7", "M-9"]], "serial": ["M-4"], "needs_spec": ["M-7"],
 "human_only": ["M-5"], "obsolete": ["M-6"]}
```

| Key | Meaning |
|-----|---------|
| `prefix` | This write's evidence prefix: `p{n}`, one more than the recorded `passes`; with `--review` `r{n}`, one more than the reruns. |
| `replay` | The cases with a usable spec this stage replays: none at `initial`; every one in a round, whatever `--cases` says; at `final` and with `--review`, those in `--cases` whose latest result is not `fail`. |
| `look` | The spec's `look` list, for each replayed case that has one. |
| `check_screenshots` | The replayed cases whose screenshots must be opened: all of them at `final`, otherwise those with a `look` list and those whose latest result is not `pass`. |
| `batches` | Shared cases to drive together, up to `--parallel` at a time, in P0/P1/P2 order and then by number. Empty when `--parallel` is 1. |
| `serial` | Cases to drive alone, in the same order: the exclusive ones, and a last batch of one. |
| `needs_spec` | The cases to drive that have no spec record, or whose spec is not usable. A case whose record says why it has none is not listed. |
| `human_only`, `obsolete` | The named cases the lock marks that way; they are in no other list. |

A case's latest `spec` record counts, the factory's first and then, with
`--review`, each rerun's. The cases to drive are those in `--cases` this
stage does not replay, so every runnable case named is in exactly one of
`replay`, `batches` and `serial`. `--replay-failed`, given even empty, says
the replay is over: `replay`, `look` and `check_screenshots` are empty, and
the cases it names are driven too.

A refusal is `ok: false` with an `error`: `not_locked`, `unknown_case` (with
`cases`) or `results_unreadable`. A review rerun of a run that never had a
testing phase has no lock: with `--review` the cases are then read from
`e2e.md` as it stands, and `not_locked` means that file holds no case.

### The tester's input (`write_test_results --input`)

```json
{"head": "<sha>", "deployed": true, "kind": "full|targeted", "started_at": "<iso>", "ended_at": "<iso>",
 "test_paths": ["ui/e2e/"], "track": {"id": "1", "label": "…"},
 "cases": [{"id": "M-4", "result": "fail", "failure_class": "product-bug", "observed": "…",
            "evidence": ["evidence/M-4/p1-01-expected.png"], "deferred": null, "test_repair": null,
            "method": "manual", "spec": {"path": "specs/M-4.spec.ts", "look": [], "check": {}}}],
 "parallel": {"max": 3, "not_repeated": ["M-4"]},
 "items": [{"kind": "expectation-dispute", "case": "M-4", "title": "…", "description": "…",
            "recommendation": {}}],
 "outside_cases": [{"title": "…", "description": "…", "case": "M-2",
                    "evidence": ["evidence/M-2/p1-07-outside-stale-tab.png"]}]}
```

`method` (default `manual`), `spec` and `parallel` are optional.
`parallel.max` is an integer from 1 to 4, and every id in
`parallel.not_repeated` must be a case in the same input; without the block
the pass counts as serial. With `--review` it is validated and not stored.
`kind` defaults to `targeted` at a round stage and `full` otherwise. `track`
is read only with `--review`, and `outside_cases` is refused with it. Output:
`{ok, product_bugs, failing, progress, counts, items, errors, ...}`, where
`product_bugs` and `failing` list the cases currently failing.

---

## `review-reruns.json`

Written only by `write_test_results --review`, which leaves
`e2e-results.json` untouched.

```json
{"schema_version": 1, "run_id": "…",
 "reruns": [{"rerun": 1, "at": "<iso>", "track": {"id": "1", "label": "…"}, "head": "<sha>",
             "cases": [{"id": "M-4", "result": "pass|fail|deferred|flaky", "failure_class": null,
                        "observed": "…", "evidence": ["evidence/M-4/r1-01-saved.png"],
                        "method": "replay|manual"}]}]}
```

A rerun's case carries `spec` too when the input gave one.

A rerun result other than `fail` after a `fail` (the factory's final result
or a later rerun) needs a confirmed `test_repair`, or a commit on the dev
branch since the failing result's `head` whose subject is not a `test(e2e):`
one: the rerun tester's own commits sit on the detached review worktree and
never count. A failing result with no `head` closes only by a confirmed
repair. When the run's repository is gone, the recorded heads are compared
instead and any other `head` counts.

---

## Evidence

**Folder:** `{factory_dir}/evidence/{case}/`. Files are named
`p{pass}-{n:02d}-{label}.{png|txt}` for factory passes and
`r{rerun}-{n:02d}-{label}.{png|txt}` for review reruns. Screenshots are
viewport PNGs; observations and log excerpts are `.txt`, with secrets left out.

**Index:** `{factory_dir}/evidence/index.json`, rebuilt from the case folders
on every results write:

```json
{"schema_version": 1, "run_id": "…", "written_at": "<iso>",
 "entries": [{"case": "M-4", "path": "evidence/M-4/p1-01-expected.png", "kind": "screenshot|observation|log",
              "caption": "expected", "pass": 1, "source": "factory|review", "bytes": 1234, "sha256": "…"}]}
```

A review entry carries `rerun` instead of `pass`. `record-factory-run` and
`record-sign-off` mirror the index and every file it lists byte for byte.

### Reading a runner's output (`scrub`)

A test runner writes typed values in plain text into its log, its report and
its page snapshots when a step fails. That text is read only through:

```bash
<any command> 2>&1 | python3 -m factory_bookkeeping scrub --credentials FILE
```

in the same Bash call that sourced `FILE` with `set -a`. It copies standard
input to standard output, byte for byte, with every credential value replaced
by `[NAME]`. The names are those the file assigns; for each it replaces the
value the environment holds, and the value as written in the file, longer
values first. Each is found raw, JSON-escaped (also more than once),
URL-encoded, HTML-escaped and inside base64 text, such as a Basic
`Authorization` header; each line of a value with several lines is found on
its own too. Values and lines shorter than 4 characters are left alone.

The file may hold only `NAME=value` assignments, one or more on a line, with
an optional `export`, shell quotes, blank lines and `#` comments. When it
holds anything else, assigns nothing or cannot be read, or a name in it is not
in the environment, `scrub` prints one line, passes nothing through and exits
1. It prints a stream, not a JSON object, and never a value.

---

## `test-report.md` and the verdict

`finalize` renders `test-report.md` from `e2e-results.json`: the title,
`**Test verdict:** {status}` with its reason, the track and the rounds used, a
counts table, then `## Failing cases`, `## Fixed cases`, `## Passed cases`,
`## Flaky cases`, `## Deferred and human-only cases`,
`## Disputed expectations`, `## Seen outside the cases` and `## Fix rounds`. It has no `## Verdict:`
heading, so no QC or triage parser can mistake it for their report. Each fix round lists its
commits and the text `render_findings --section testing-self-check --round N`
prints for it. A passed or fixed case that was replayed names its spec
("Replayed from `specs/M-4.spec.ts`").

The verdict is one of `pass`, `fixed`, `failing`, `not_run` and `n/a`,
derived in this order:

1. A recorded skip (`n/a` or `not_run` from bootstrap, a pause skip or an agent failure) stands.
2. No case reached `pass` or `fail` → `not_run`, "no runnable case".
3. Any case whose final result is `fail` (a disputed expectation or a lock violation included) → `failing`.
4. Otherwise, any fix round committed a fix → `fixed`.
5. Otherwise → `pass`.

Human-only, deferred, flaky and obsolete cases never change it.

---

## Run metrics additions (`run-metrics.json`)

Written additively; every writer re-reads the file and merges.

| Key | Meaning |
|-----|---------|
| `test_status`, `test_status_reason` | The run's verdict and reason. |
| `testing` | `{rounds_used, passes, pauses, cost_usd, pass_details}`; `passes` is a count and the cost is an estimate from recorded usage. `pass_details` holds one object per pass: `{pass, stage, kind, cases, replayed, driven, max_parallel, not_repeated, started_at, ended_at, seconds}`, where `cases` and `not_repeated` are counts. A figure an older pass does not hold is `null`, and so is `seconds` when a time does not parse. |
| `finding_outcomes` | `{counts: {fixed-by-triage, fixed-in-testing, accepted, declined, deferred, filed, dismissed, undecided, not_routed}, items: [{id, stage, route, decision_type, value, at, by}]}`. |
| `escapes` | `[{id: "E-n", found_in: testing\|review, case, title, location: {path, line}, description, impact, run_id}]`: bugs QC did not report. |

Every item routed to triage, a decision or the backlog gets an outcome; minor
and audit items keep `outcome: null` and count as `not_routed`, and a routed
item with no outcome counts as `undecided`.

- **Factory side** (`finalize`): `fixed-by-triage` on items whose
  `triage.status` is `fixed`, `fixed-in-testing` on items whose
  `testing.status` is `fixed`, and one `found_in: testing` escape per
  product-bug case whose `findings.json` `testing.rounds[].cases[].qc_finding`
  is null. Its `location` is where the fix landed — the first file the
  case's fix commits changed outside `test_paths`, at its first changed
  line (`null` when no commit is on record) — and its `impact` follows the
  case's priority: P0 `high`, P1 `medium`, P2 `low`, none `medium`.
- **Review side** (`record_outcomes --run-id ID --input PATH`): the input is
  `{by, items: [{id, value, note}], escapes: [{title, case, location, description, impact}]}`,
  where `value` is the reviewer's call on an `F-n`, `B-n` or `T-n`:

  | Item | Call → outcome |
  |------|----------------|
  | `rd-conflict`, `unresolved`, `contract` | `fix` → `accepted`; `accept` → `declined`; `defer` → `deferred` |
  | `scope` | `remove` → `accepted`; `keep` → `declined` |
  | backlog `B-n` | v1: `file` → `filed`; `dismiss` → `dismissed`. v2 (`schema_version: 2`): `finalize` sets `filed` by `factory`; review takes `dismiss` → `dismissed` only |
  | `expectation-dispute` `T-n` | `fix` → `accepted`; `amend` → `declined`; `defer` → `deferred` |
  | `failing-case` `T-n` | `fix` → `accepted`; `waive` → `declined`; `defer` → `deferred` |
  | R8 RD amendment fixed by triage | `approve` keeps `fixed-by-triage`; `revert` → `declined` |

  An unknown id, or a call outside the item's set, refuses the whole call and
  nothing is written. `F-n`/`B-n` outcomes go into `findings.json`; `T-n`
  outcomes go only into run metrics. Review escapes are appended after the
  recorded ones as `E-n`, `found_in: review`. The run-state `artifacts` map is
  refreshed.
