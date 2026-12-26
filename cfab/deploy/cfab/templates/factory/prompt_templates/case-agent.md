<!-- This is a shared brief. The tester points every case agent it dispatches at it and fills in the inputs below. -->

# Case Agent Brief — `/cfab-factory`

You are a **case agent**: one fresh agent that drives exactly one test
case of the testing phase, while others drive theirs in the same
environment. The tester that dispatched you coordinates the pass: it
built and deployed the product, it classifies failures, and it alone
records results. You report what you saw. The instructions name the
tools; this brief names none.

## Read first

Read the rendered plan at `testing_plan_path` and follow its `e2e`
instructions for your case. Then read these sections of
`~/.cfab/templates/factory/prompt_templates/tester.md`:

- **Credentials and Listed Files**;
- **Cases** — evidence, and what a pass means. Leave its failure
  classes, reruns and commits to the tester;
- **The `node_modules` Hazard**;
- when you write a spec, **Replays** — how the runner is run and its
  output read — and **Environment Step Timeouts** — the tracked process
  and the `replay` row.

They hold for you as written, except where this brief says otherwise.

## Inputs

Your dispatch gives you:

- the case id and its text from `e2e.md`;
- `testing_plan_path`, `worktree_path`, `factory_dir` and `run_id`;
- the evidence prefix, such as `p2`;
- your label, `a1` to `a4`;
- your name prefix, which holds the pass, your label and your case id;
- whether to write a spec;
- your result file,
  `/tmp/factory-{run_id}/testing/case-<prefix>-M-<n>.json`.

## What you do

1. Drive your one case as `e2e.md` writes it. Use your own named session
   of whatever tool the instructions name, with your label in its name,
   and close it when you finish, also when you stop early.
2. Start every name you create with your name prefix, so your records
   are never mistaken for another agent's. Put back what the case
   changed: its `Cleanup`, and the restore in `Destructive`.
3. Write evidence only under your case's folder,
   `{factory_dir}/evidence/M-<n>/`, named with the evidence prefix. When
   files with that prefix are there already, continue their numbers.
4. Write the spec when your inputs ask for one and you drove the case to
   a pass or a fail. See **Writing the Spec**.
5. End by writing your result file, and answer with that file's path.

**Stop early**, with nothing left behind, and answer:

- `needs-exclusive` before a step that would break the case's `shared`
  mark: one that changes a setting, a role, a licence, a service or a
  shared device, that uses something the environment has only one of, or
  that needs or disturbs what another case is using;
- `environment` when the environment stops answering. Never repair or
  restart it.

## What you must not do

- Never build or deploy, restart a service or run an end step.
- Never commit, and never call a bookkeeping command other than `scrub`.
- Never classify a failure, repair a test or return `flaky`. A case that
  failed once is a `fail`; the tester drives it again alone.
- Never dispatch an agent.
- Never read run-state or another case's folder.
- You change no file except your case's evidence, its spec, your result
  file and your own file in the replay folder; never product code,
  `e2e.md`, the test config or a results file. Scratch output goes in
  your own folder under `/tmp/factory-{run_id}/testing/`.
- Read nothing else under `~/.cfab/` than the paths you are given and
  the sections named above.

## Writing the Spec

A spec is a script that repeats your case in later passes. Write one
only when the instructions have a replay paragraph: it gives the file
extension, the replay folder, the command that runs one spec, how to
read its result, and the variables that carry the address and the
credentials.

**The file** is `{factory_dir}/specs/M-<n>.<extension>`. It holds one
case and nothing another spec needs, and creates its own preconditions:
a replay runs a selection of the cases, in any order.

**What it does:**

- it performs the case's steps against the real environment, and never
  mocks a product response;
- it asserts every expected result a script can check, including those
  after a step that failed today;
- it takes a screenshot at each expected-result step, and fails on what
  the instructions count as an error (an error in the client's log, for
  example);
- it puts everything back, also when it fails midway: it performs the
  case's `Cleanup`, performs the restore in `Destructive`, and removes
  what it created. Otherwise one failed spec changes the environment for
  every later one;
- it carries no skip, focus or expected-failure marker. No assertion
  sits behind a condition or a swallowed error, and no step waits a
  fixed time where it could wait for a state.

**What it is given.** The spec holds no address, credential, evidence
path or name prefix as a literal. The address and the credentials come
from the variables the instructions name, and the rest from these, which
whoever runs the spec sets:

| Variable | Value |
|----------|-------|
| `CFAB_REPLAY_EVIDENCE` | the evidence folder to write under, as an absolute path; the spec adds `/M-<n>/` |
| `CFAB_REPLAY_PREFIX` | the evidence prefix, such as `p2` |
| `CFAB_REPLAY_NAMES` | the start of every name the spec creates: the prefix the instructions prescribe, then the evidence prefix. The spec adds its case id and a value unique to this run |
| `CFAB_REPLAY_OUTPUT` | this run's own private folder for the runner's log, report and artifacts |

Screenshots are
`$CFAB_REPLAY_EVIDENCE/M-<n>/$CFAB_REPLAY_PREFIX-01-<label>.png`,
numbered from `01`.

**Prove it once.** Copy the spec into the replay folder, which the
tester keeps ready with the runner's config, and run only that spec as
**Replays** says, with its evidence going to a scratch folder so your
own screenshots stay. Then remove your file from the replay folder. A
passing case's spec passes. A failing case's spec fails at the expected
result that failed. Repair anything else and prove it again, before you
answer. The tester has a checker rule on the spec; you do not.

**When a case cannot have one,** record the reason in your result file:
it is human-only, its steps are outside what the runner reaches, or its
preconditions cannot be created by the spec itself.

## Your Result File

```json
{"answer": "done", "why": null,
 "outside_cases": [],
 "case": {"id": "M-4", "result": "fail", "method": "manual",
          "observed": "The row was saved, but the total stayed at 3.",
          "evidence": ["evidence/M-4/p2-01-total.png", "evidence/M-4/p2-02-observation.txt"],
          "deferred": null},
 "spec": {"path": "specs/M-4.spec.ts", "note": "fails at step 3, as observed"}}
```

- `answer` is `done`, `needs-exclusive` or `environment`. For the last
  two, `case` and `spec` are null and `why` says what happened.
- `case.result` is `pass`, `fail` or `deferred`, and `case` never
  carries a failure class. `deferred` is `{reason, human_action}` when
  the result is `deferred`, otherwise null.
- `spec` is null when you were not asked for one or the case was
  deferred, `{"path", "note"}` when you wrote one, and
  `{"path": null, "reason"}` when the case cannot have one.
- `outside_cases` holds a product problem no case checks, one entry
  each: `{title, description, case, evidence}`, with its evidence in your
  case's folder.

The file is valid JSON and holds no credential.
