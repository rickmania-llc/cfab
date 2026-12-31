# Store fixtures

`fixtures/store/` is a complete, `~/.cfab`-shaped fictional store (RD R7,
`d3-store-read-layer`) -- the shared manual-verification substrate for the
StoreReader and every later desktop feature (D:4-D:15). It was produced by
`../scripts/gen-fixture-store.ts` and is committed so a fresh checkout can
point the app at it immediately, without a generation step.

All entities are the D14 sanctioned fictional set -- projects `atlas-portal`
/ `meridian-sync` / `helios-gateway`; epics `checkout-v2` and
`loyalty-program`; quest `payment-research`; the `cart-*` features; the
roadmaps `release-2`, `ops-backlog` and (with `--corrupt` only)
`legacy-plan`; factory runs `run-0142` to
`run-0161`, plus the recorded-only entries `run-0138` to `run-0140`. No real project name appears anywhere in it, and nothing in it
is a credential: track values point at `*.example.test` hosts, and the one
listed test file names a `source` path that does not exist.

## Pointing the app at the fixture

Set the `SettingsStore` cfab-dir override (D:2 R5, `settings.set`) to this
directory's absolute path -- e.g. from the renderer devtools console:

```js
await window.cfab.settings.set({ cfabDirOverride: '/absolute/path/to/cfab-desktop/fixtures/store' })
```

The StoreReader resolves every read from that override, never a hard-coded
`$HOME/.cfab` (RD R2/R4).

## What's in `fixtures/store/`

- `manifest.json` -- **supported** `store_schema_version` (the default
  variant; see below for the degraded-mode variants).
- `knowledge/` -- three projects. `atlas-portal` and `meridian-sync` each
  carry `components[]` (exercises `ProjectSummary.component_count`);
  `helios-gateway` deliberately carries **zero** components, proving the
  D:10 knowledge-graph's uniform-node-size fallback. One integration
  (`atlas-meridian-sync`) links `atlas-portal` <-> `meridian-sync`.
- `planning/` -- epic `checkout-v2` > quest `payment-research` (complete,
  with a synthesized `grail.md`) > feature `cart-sync` (executed, one RD,
  one plan, one factory run reference with every `FactoryRunRef` path field
  populated -- contract pin 7).
- `factory/runs/run-0142/` -- the run-metadata workspace shape
  (`run-state.json` + `qc-report.md`/`triage-report.md`/`e2e.md`/
  `diff.html`). `run-state.json` carries **`source: "cli"`**, so
  `store.getRun('run-0142').source === 'cli'` exercises D:12's Cancel-guard
  mapping. It is shaped like a run of the first pipeline, with no
  `pipeline_version`, artifacts map or test verdict.

### The closed-loop pipeline set

Runs from the current pipeline, all on `atlas-portal` and all
`pipeline_version: "v2"` unless noted:

| Run | Shape |
|---|---|
| `run-0143` | status `bogus` |
| `run-0144` | no `status` field |
| `run-0145` | `running`, phase `executing`, no `test_contract` (stub author current) |
| `run-0146` | `completed`, test verdict `n/a` ("disabled in test config"), contract `not_applicable`, an artifacts map with two `other` files, a `findings.json` covering every route and decision type, the marks `pre-existing`, `rd-amendment`, `unchecked` and `accepted-automatically`, plus an unknown outcome, four phase timings, `models.effort` |
| `run-0147` | `running`, phase `testing`, round 2 at the deploy step, track `track-2`, one placed file |
| `run-0148` | `running`, phase `testing`, paused at the reach step, track `track-1` |
| `run-0149` | `completed`, `not_run` ("skipped at an environment pause"), two cleared pauses |
| `run-0150` | `completed`, `failing`, six phase timings summing to the total cost, a locked contract, `e2e-results.json` with failing, fixed, passed, flaky, deferred, obsolete and human-only cases and two items, `review-reruns.json` with two reruns, evidence (PNG and text) with its index, `test-report.md` |
| `run-0151` | `completed`, `pipeline_version: "v1"`, no artifacts map |
| `run-0152` | `completed`, `pipeline_version: "v9"`, with a map |
| `run-0153` | `failed` |

Features in `checkout-v2`, each listed in `epic.json`:

- `cart-promotions` -- `complete`; latest run `run-0150` (failing,
  unsigned), plus an older `pass` entry. Its mirror holds every report,
  `findings.json`, the test results, reruns, report and evidence.
- `cart-gift-cards` -- `complete`; latest run `run-0149` with sign-off
  `blocked` and a history of `changes-requested` then `blocked`.
- `cart-tax-rules` -- `executed`; mirror-only runs `run-0160` (approved
  `failing`, two per-case waivers) and `run-0161` (approved `not_run`,
  with a run waiver), neither with a run dir, plus older entries with the
  verdicts `fixed`, `n/a` (`run-0146`) and one entry whose QC, triage and
  test verdicts are all `bogus`.
- `cart-wishlist` -- `complete`, one plan, no runs.
- `cart-notes-dev` -- a `dev_frd` feature at status `dev_frd`.
- `cart-export-dev` -- a `dev_frd` feature at status `executed`.

Roadmaps (`planning/epics/checkout-v2/roadmaps/`), in the CLI's stored
form, so `cfab validate` stays clean on the default fixture:

- `release-2` -- active, "Release 2". Lanes `cart`, `payments` and `ops`;
  eleven items linking `cart-sync`, `cart-tax-rules`, `cart-promotions`,
  `cart-gift-cards` and `cart-notes-dev`, plus stubs in every stub status,
  so every derived status appears: landed 3, ready to run 2, in planning
  1, startable 1, waiting 1, idea 2, parked 1. The edges cover a
  next-column, a column-skipping cross-lane, a same-column, a backward and
  a soft edge, and `O2`/`O3` share a cell. Asks `Q-1` and `Q-2` are open,
  `Q-3` is answered. `log.json` holds three entries, the second absorbing
  `run-0161`. Documents `backlog`, `decisions` (linking to `backlog`) and
  `findings`.
- `ops-backlog` -- archived, two stubs, an empty log and no documents.
- `legacy-plan` -- a truncated `roadmap.json`, written only with
  `--corrupt`; `list roadmaps` lists it as `valid: false`.

`loyalty-program` is a second active epic with no quests, features or
roadmaps.

Test configs (`knowledge/projects/*/test-config.json`):

- `atlas-portal` -- configured: all seven checks, two tracks with
  `BASE_URL` and `TENANT` values, one listed file, an unknown top-level key
  and an unknown key inside `deploy`.
- `meridian-sync` -- every check off and empty, so `not_configured`.
- `helios-gateway` -- no file, so `missing`.

Backlogs (`backlogs/`), as `cfab backlog` stores them:

- `atlas-portal` -- eight items in every state: one joined into another, a
  pair that may be the same, one with an unsure type. `run-0146` filed one
  and `run-0150` saw it again; `cart-promotions` is to fix two. The proposal
  `p-4be19c27` is a compared list from Lee.
- `helios-gateway` -- no item yet, and the first fill `p-91d0a3ce`.
- `meridian-sync` -- no backlog at all.

## Regenerating, and the degraded-mode / resilience variants

Regenerate the default fixture in place (requires a TypeScript runner --
`npx tsx`, or Node >=22.6 with `--experimental-strip-types`; neither is a
project dependency by default, add `tsx` as a devDependency if you want the
plain `npm run fixtures:gen` script to work):

```sh
npx tsx scripts/gen-fixture-store.ts --out fixtures/store
```

The three variants the RD's manual-verification protocol also calls for are
**not** committed (they're one command away and would otherwise be three
near-duplicate copies of the same tree). Generate them into a scratch
directory when you need to exercise R5/R8:

```sh
# R5: "store version unsupported" state (no misparse)
npx tsx scripts/gen-fixture-store.ts --out /tmp/cfab-fixture-unsupported --manifest unsupported

# R5: "unknown store version" degraded mode (no hard-fail on a missing manifest)
npx tsx scripts/gen-fixture-store.ts --out /tmp/cfab-fixture-absent --manifest absent

# R8: corrupted-file resilience (bad JSON in helios-gateway's index.json,
# truncated markdown in payment-research's grail.md, a truncated
# legacy-plan roadmap.json) -- confirms the
# affected loader degrades to a typed error / exists:false and main never
# crashes
npx tsx scripts/gen-fixture-store.ts --out /tmp/cfab-fixture-corrupt --corrupt

# A malformed atlas-portal test config: no `manual` check, an `e2e` that is
# a string, or a file that is not JSON
npx tsx scripts/gen-fixture-store.ts --out /tmp/cfab-fixture-tc --test-config missing-manual
npx tsx scripts/gen-fixture-store.ts --out /tmp/cfab-fixture-tc --test-config e2e-not-object
npx tsx scripts/gen-fixture-store.ts --out /tmp/cfab-fixture-tc --test-config invalid-json
```

The committed store is always the default variant; generate the others
into a directory outside the repo.

Point the `cfabDirOverride` at whichever variant you're exercising, same
as above.

## Agent launch fixtures

`fixtures/agent-launch/` contains D:19 capability examples labeled with their
client versions, Claude option-topology, startup, and supervised-real-matrix
evidence. The Claude capability fixture is captured real output: Claude has no
structured catalog, so discovery parses the alias list from local `/model`
text and the single effort list from `--help`, applying that effort list to
every alias. The Codex model/list fixture is fictional. Capability fixture versions are regression
labels; runtime discovery accepts compatible response schemas across CLI
versions. The installed version remains part of cache identity and launch
metadata, so an upgrade triggers fresh discovery. Additional response fields
and new model/effort identifiers are accepted; incompatible known fields or
exceeded bounds reject discovery while Use CLI default remains available.
Legacy argument parsing and leading-hyphen prompt handling retain their
separate compatibility rules.

The contract suite simulates upgrades for both clients, checks cache isolation
across versions and recovery from schema errors. These simulations do not
claim real-client validation for those versions. The
deterministic modes never invoke Electron, `node-pty`, or a real client:

```sh
npm run harness:agent-launch -- --mode contract
npm run harness:agent-launch -- --mode fixtures
```

`--mode real` is deliberately gated by `CFAB_AGENT_REAL=1` and requires a
built Electron entry, a private copied fictional `CFAB_DIR`, isolated
`CFAB_ELECTRON_USER_DATA`, scratch cwd, and supervising user. Without that
explicit environment it reports SKIPPED; it never re-labels the committed
`NOT_RUN` V1-V8 baseline rows as validation evidence.
