/**
 * Logic checks for the desktop's roadmap views: the name rules, the wire narrowing, the CLI reads, the
 * roadmap reader and its cache, topics, sessions, actions and the graph helpers. Plain Node with stand-ins:
 * it starts no app, no Electron and no real `cfab`, and writes only under its own temporary folders.
 *
 * Usage: npx tsx scripts/run-roadmap-harness.ts [R<N>]    (exit 0 = every check passed; R<N> runs one step's checks)
 */

import assert from 'node:assert/strict'
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { isDocName, isEpicArg, isFeatureArg, isItemId, isRoadmapSlug } from '../src/shared/roadmap/roadmapIds'
import {
  asRoadmapItems,
  asRoadmapList,
  asRoadmapLog,
  asRoadmapProblems,
  asRoadmapView,
  ROADMAP_COLUMNS,
  ROADMAP_ITEM_STATUSES
} from '../src/shared/roadmapShapes'
import { CliInvoker } from '../src/main/cli/CliInvoker'
import { toDataResult, type DataResult } from '../src/main/cli/envelope'
import type { SpawnCliOptions, SpawnResult } from '../src/main/cli/spawn'
import { toRoadmapRead } from '../src/main/store/roadmapRead'
import { RoadmapReader, type RoadmapViewSource } from '../src/main/store/roadmapReader'
import { StoreReader } from '../src/main/store/StoreReader'
import { getRuns } from '../src/main/store/loaders/factory'
import { resolveEntityRef } from '../src/shared/resolveEntityRef'
import { roadmapDocPath } from '../src/shared/roadmap/roadmapPaths'
import { createReadGuard } from '../src/shared/readGuard'
import { classifyPath } from '../src/main/watch/topicMap'
import { queryKeysForTopic, type Invalidation } from '../src/shared/topicBindings'
import { ownActivityEntry, toActivityEntry } from '../src/main/watch/activityClassifier'
import { Coalescer, type CoalescedEmission } from '../src/main/watch/coalescer'
import type { EntityRef, TopicEvent } from '../src/shared/types/topics'
import { deriveEpicSlug, entityRefPath, matchesAttachment } from '../src/main/sessions/attachmentMatch'
import { attachmentToEntityRef } from '../src/main/notifications/attachmentEntityRef'
import { roadmapLaunch } from '../src/shared/roadmap/roadmapActions'
import type { SessionAttachment } from '../src/shared/ipc'
import { chipLabel, columnLabel, ROADMAP_STATUSES, roadmapStatusStyle } from '../src/shared/roadmap/roadmapStatus'
import { roadmapDeleteNote, roadmapsByEpic, stripEntries, summarizeRoadmapsByEpic } from '../src/shared/roadmap/roadmapSummary'
import type { FeatureRoadmapItem, RoadmapListEntry, RoadmapView } from '../src/shared/types/roadmap'
import { layoutRoadmap, type RoadmapLayout } from '../src/shared/roadmap/roadmapLayout'
import { routeEdges, type RoutedEdge } from '../src/shared/roadmap/roadmapEdges'
import { dependentsOf, traceSet } from '../src/shared/roadmap/roadmapTrace'
import { filterItems, sortAsks, sortItems } from '../src/shared/roadmap/roadmapTable'
import type { RoadmapAsk } from '../src/shared/types/roadmap'
import {
  allChecksPassed,
  harnessCheckLines,
  harnessSummaryLine,
  ROADMAP_SKIP_DETAIL,
  skippedRoadmapChecks,
  type HarnessCheckResult
} from '../src/main/cli/contractHarness'

interface Check { id: string; description: string; pass: boolean; detail?: string }
type Definition = [string, () => void | Promise<void>]
type Rec = Record<string, unknown>

async function runChecks(definitions: Definition[]): Promise<Check[]> {
  const checks: Check[] = []
  for (const [name, check] of definitions) {
    const match = /^\[([^\]]+)\]\s*(.*)$/.exec(name)
    const id = match ? match[1] : name
    const description = match ? match[2] : name
    try {
      await check()
      checks.push({ id, description, pass: true })
    } catch (error) {
      checks.push({ id, description, pass: false, detail: error instanceof Error ? error.message : String(error) })
    }
  }
  return checks
}

const TEMP_DIRS: string[] = []

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

const ZERO_STATUS = { landed: 0, ready_to_run: 0, in_planning: 0, startable: 0, waiting: 0, idea: 0, parked: 0 }
const ZERO_COLUMN = { landed: 0, now: 0, next: 0, after: 0, later: 0 }

interface ItemSpec {
  id: string
  title: string
  lane: string
  horizon: string
  order: number
  size?: string
  note?: string
  depends_on?: string[]
  soft_depends_on?: string[]
  feature?: [string, string, string]
  stub_status?: string
  status: string
  column: string
  cell_index: number
  blocked_by?: string[]
  open_asks?: string[]
}

function roadmapItem(spec: ItemSpec): Rec {
  return {
    id: spec.id,
    title: spec.title,
    lane: spec.lane,
    horizon: spec.horizon,
    order: spec.order,
    size: spec.size ?? null,
    note: spec.note ?? null,
    brief: null,
    depends_on: spec.depends_on ?? [],
    soft_depends_on: spec.soft_depends_on ?? [],
    feature: spec.feature ? spec.feature[0] : null,
    stub_status: spec.feature ? null : spec.stub_status ?? null,
    status: spec.status,
    column: spec.column,
    cell_index: spec.cell_index,
    blocked_by: spec.blocked_by ?? [],
    open_asks: spec.open_asks ?? [],
    feature_name: spec.feature ? spec.feature[1] : null,
    feature_status: spec.feature ? spec.feature[2] : null,
    feature_size: null,
    latest_run: null,
    factory_run: null
  }
}

/** The fixture's `release-2` as `show roadmap` answers it, with every derived field filled in. */
function release2View(): Rec {
  const items = [
    roadmapItem({ id: 'C1', title: 'Cart sync', lane: 'cart', horizon: 'now', order: 0, size: 'M', note: 'shipped', feature: ['cart-sync', 'Cart Sync', 'executed'], status: 'landed', column: 'landed', cell_index: 0 }),
    roadmapItem({ id: 'P1', title: 'Tax rules', lane: 'payments', horizon: 'now', order: 0, feature: ['cart-tax-rules', 'Cart Tax Rules', 'executed'], status: 'landed', column: 'landed', cell_index: 0 }),
    roadmapItem({ id: 'O0', title: 'Checkout hotfix', lane: 'ops', horizon: 'now', order: 0, size: 'S', note: 'Fixed by hand in 4f2a9c1', stub_status: 'done', status: 'landed', column: 'landed', cell_index: 0 }),
    roadmapItem({ id: 'C2', title: 'Promotions', lane: 'cart', horizon: 'now', order: 1, note: 'plan ready', depends_on: ['C1'], feature: ['cart-promotions', 'Cart Promotions', 'complete'], status: 'ready_to_run', column: 'now', cell_index: 0 }),
    roadmapItem({ id: 'C3', title: 'Bundle pricing', lane: 'cart', horizon: 'now', order: 2, size: 'M', soft_depends_on: ['P2'], stub_status: 'startable', status: 'startable', column: 'now', cell_index: 1 }),
    roadmapItem({ id: 'C4', title: 'Promotion stacking', lane: 'cart', horizon: 'next', order: 0, size: 'L', depends_on: ['C2'], stub_status: 'waiting', status: 'waiting', column: 'next', cell_index: 0, blocked_by: ['C2'], open_asks: ['Q-1'] }),
    roadmapItem({ id: 'P2', title: 'Gift cards', lane: 'payments', horizon: 'next', order: 0, note: 'plan ready', depends_on: ['C1'], feature: ['cart-gift-cards', 'Cart Gift Cards', 'complete'], status: 'ready_to_run', column: 'next', cell_index: 0, open_asks: ['Q-2'] }),
    roadmapItem({ id: 'O1', title: 'Order notes', lane: 'ops', horizon: 'next', order: 0, note: 'dev FRD', depends_on: ['O2'], feature: ['cart-notes-dev', 'Cart Notes (dev)', 'dev_frd'], status: 'in_planning', column: 'next', cell_index: 0, blocked_by: ['O2'] }),
    roadmapItem({ id: 'P3', title: 'Store credit', lane: 'payments', horizon: 'after', order: 0, size: 'L', stub_status: 'parked', status: 'parked', column: 'after', cell_index: 0 }),
    roadmapItem({ id: 'O2', title: 'Usage dashboard', lane: 'ops', horizon: 'later', order: 0, size: 'S', stub_status: 'idea', status: 'idea', column: 'later', cell_index: 0 }),
    roadmapItem({ id: 'O3', title: 'Export audit', lane: 'ops', horizon: 'later', order: 0, size: 'S', depends_on: ['O2'], stub_status: 'idea', status: 'idea', column: 'later', cell_index: 1, blocked_by: ['O2'] })
  ]
  const byId = (id: string): Rec => items.find((entry) => entry.id === id) as Rec
  byId('C2').factory_run = { run_id: 'run-0147', status: 'running', phase: 'execute', started_at: '2026-08-06T12:40:00Z' }
  byId('P2').latest_run = {
    run_id: 'run-0149', plan_slug: '1-cart-gift-cards-plan', status: 'completed', qc_status: 'pass', triage_status: 'pass',
    test_status: 'not_run', completed_at: '2026-08-07T09:00:00Z', sign_off: { outcome: 'blocked', signed_at: '2026-08-07T10:00:00Z' }
  }
  return {
    epic: 'checkout-v2',
    slug: 'release-2',
    name: 'Release 2',
    summary: 'Order of work for the release 2 checkout',
    status: 'active',
    created_at: '2026-08-02T09:00:00Z',
    updated_at: '2026-08-08T10:00:00Z',
    last_activity_at: '2026-08-08T10:00:00Z',
    token: 'sha256:fixture',
    horizons: ['now', 'next', 'after', 'later'],
    columns: ['landed', 'now', 'next', 'after', 'later'],
    lanes: [
      { id: 'cart', name: 'Cart', subtitle: 'baskets and promotions', index: 0 },
      { id: 'payments', name: 'Payments', subtitle: 'gift cards and tax', index: 1 },
      { id: 'ops', name: 'Ops', subtitle: 'notes and tooling', index: 2 }
    ],
    items,
    asks: [
      { id: 'Q-1', title: 'Can stacking wait for release 3?', detail: 'Stacking doubles the promotions test surface.', recommendation: 'Yes: ship single promotions first', items: ['C4'], status: 'open', answer: null, opened_at: '2026-08-08T10:00:00Z', closed_at: null },
      { id: 'Q-2', title: 'Which receipt format for gift cards?', detail: null, recommendation: 'PDF attached to the email', items: ['P2'], status: 'open', answer: null, opened_at: '2026-08-06T13:00:00Z', closed_at: null },
      { id: 'Q-3', title: 'Keep the current tax engine?', detail: null, recommendation: null, items: ['P1'], status: 'answered', answer: 'Yes, until the Q4 audit', opened_at: '2026-08-02T09:00:00Z', closed_at: '2026-08-06T13:00:00Z' }
    ],
    counts: {
      items: 11,
      by_status: { landed: 3, ready_to_run: 2, in_planning: 1, startable: 1, waiting: 1, idea: 2, parked: 1 },
      by_column: { landed: 3, now: 2, next: 3, after: 1, later: 2 },
      open_asks: 2,
      documents: 3
    },
    latest_log: { seq: 3, at: '2026-08-08T10:00:00Z', summary: 'Opened the stacking question and parked store credit', by: 'cfab-planner' },
    log_count: 3,
    documents: [
      { name: 'backlog', title: 'Backlog', bytes: 120, updated_at: '2026-08-02T09:00:00Z' },
      { name: 'decisions', title: 'Decisions', bytes: 240, updated_at: '2026-08-06T13:00:00Z' },
      { name: 'findings', title: 'Findings', bytes: 80, updated_at: '2026-08-02T09:00:00Z' }
    ],
    issues: []
  }
}

/** A valid `show roadmap` data object, with top-level keys replaced by `overrides`. */
function view(overrides: Rec = {}): Rec {
  return { ...release2View(), ...overrides }
}

/** A valid `list roadmaps` entry, with keys replaced by `overrides`. */
function listEntry(overrides: Rec = {}): Rec {
  const base = release2View()
  return {
    epic: 'checkout-v2',
    slug: 'release-2',
    name: 'Release 2',
    summary: base.summary,
    status: 'active',
    created_at: base.created_at,
    updated_at: base.updated_at,
    last_activity_at: base.last_activity_at,
    counts: clone(base.counts),
    latest_log: clone(base.latest_log),
    documents: 3,
    valid: true,
    ...overrides
  }
}

function itemsOf(data: Rec): Rec[] {
  return data.items as Rec[]
}

function featureEntry(overrides: Rec = {}): Rec {
  return {
    roadmap: 'release-2', roadmap_name: 'Release 2', item: 'C2', title: 'Promotions', lane: 'cart',
    lane_name: 'Cart', horizon: 'now', status: 'ready_to_run', column: 'now', ...overrides
  }
}

function step1Checks(): Definition[] {
  const b = (n: number): string => 'b'.repeat(n)
  return [
    ['[R1-T1] R-1: the item id rule accepts ordinary ids and a 32-character id', () => {
      for (const id of ['C3', 'Q-1', 'x.y_z', `A${b(31)}`]) assert.equal(isItemId(id), true, id)
    }],
    ['[R1-T2] R-1: the item id rule refuses a 33-character id', () => {
      assert.equal(isItemId(`A${b(32)}`), false)
    }],
    ['[R1-T3] R-1: the item id rule refuses a leading dash, dot-dot, spaces, slashes and the empty string', () => {
      for (const id of ['-x', '..', 'x..y', 'a b', 'x/y', '']) assert.equal(isItemId(id), false, id)
    }],
    ['[R1-T4] R-1: the roadmap slug rule accepts a 64-character slug and refuses 65', () => {
      assert.equal(isRoadmapSlug('release-2'), true)
      assert.equal(isRoadmapSlug('a'.repeat(64)), true)
      assert.equal(isRoadmapSlug('a'.repeat(65)), false)
    }],
    ['[R1-T5] R-1: the roadmap slug rule refuses uppercase, underscores, dots, a leading dash and the empty string', () => {
      for (const slug of ['Release-2', 'ops_backlog', 'a.b', '-x', '--help', '']) assert.equal(isRoadmapSlug(slug), false, slug)
    }],
    ['[R1-T6] R-1: the epic rule accepts store slugs and refuses unsafe values', () => {
      for (const epic of ['checkout-v2', 'Epic.1_x']) assert.equal(isEpicArg(epic), true, epic)
      for (const epic of ['', '..', 'a..b', 'a/b', '-x', '--help', 'a b']) assert.equal(isEpicArg(epic), false, epic)
    }],
    ['[R1-T7] R-1: the feature rule matches the epic rule', () => {
      assert.equal(isFeatureArg('cart-promotions'), true)
      for (const feature of ['-x', '..', 'a/b']) assert.equal(isFeatureArg(feature), false, feature)
    }],
    ['[R1-T8] R-1: the document name rule follows the roadmap slug rule', () => {
      assert.equal(isDocName('backlog'), true)
      for (const name of ['Backlog', '../x', 'back log', '', 'a'.repeat(65)]) assert.equal(isDocName(name), false, name)
    }],
    ['[R1-T9] R-2: asRoadmapView returns a full contract object unchanged', () => {
      const full = release2View()
      itemsOf(full)[3].brief = 'Ship the promotions engine.'
      itemsOf(full)[3].size = 'L'
      itemsOf(full)[3].feature_size = 'L'
      itemsOf(full)[3].latest_run = clone(itemsOf(full)[6].latest_run)
      full.issues = [{ item: 'C2', reason: 'missing_feature' }, { item: null, reason: 'log_unreadable' }]
      assert.deepEqual(asRoadmapView(clone(full)), full)
    }],
    ['[R1-T10] R-2: missing view-level optional fields take their empty values', () => {
      const data = view()
      for (const key of ['summary', 'issues', 'documents', 'asks', 'latest_log']) delete data[key]
      const result = asRoadmapView(data)
      assert.ok(result)
      assert.equal(result.summary, null)
      assert.equal(result.latest_log, null)
      assert.deepEqual([result.issues, result.documents, result.asks], [[], [], []])
    }],
    ['[R1-T11] R-2: missing item-level optional fields take their empty values', () => {
      const data = view()
      const c2 = itemsOf(data).find((entry) => entry.id === 'C2') as Rec
      for (const key of ['note', 'brief', 'size', 'latest_run', 'factory_run']) delete c2[key]
      const result = asRoadmapView(data)
      const narrowed = result?.items.find((entry) => entry.id === 'C2')
      assert.ok(narrowed)
      assert.deepEqual([narrowed.note, narrowed.brief, narrowed.size, narrowed.latest_run, narrowed.factory_run], [null, null, null, null, null])
      assert.deepEqual([narrowed.id, narrowed.title, narrowed.lane, narrowed.status, narrowed.column, narrowed.cell_index],
        ['C2', 'Promotions', 'cart', 'ready_to_run', 'now', 0])
    }],
    ['[R1-T12] R-2: wrong-typed optional fields take their empty values', () => {
      const result = asRoadmapView(view({ summary: 42, asks: 'x', latest_log: 'x' }))
      assert.ok(result)
      assert.equal(result.summary, null)
      assert.deepEqual(result.asks, [])
      assert.equal(result.latest_log, null)
    }],
    ['[R1-T13] R-2: counts come out with every status and every column key', () => {
      const result = asRoadmapView(view({ counts: { items: 3, by_status: { landed: 3 }, by_column: {}, open_asks: 0, documents: 0 } }))
      assert.ok(result)
      assert.deepEqual(result.counts.by_status, { ...ZERO_STATUS, landed: 3 })
      assert.equal(result.counts.by_status.parked, 0)
      assert.deepEqual(result.counts.by_column, ZERO_COLUMN)
    }],
    ['[R1-T14] R-2: an unknown item status keeps its raw text', () => {
      const data = view()
      itemsOf(data)[0].status = 'blocked'
      assert.equal(asRoadmapView(data)?.items[0].status, 'blocked')
    }],
    ['[R1-T15] R-2: asRoadmapView returns null for a non-object or missing arrays', () => {
      const without = (key: string): Rec => { const data = view(); delete data[key]; return data }
      for (const input of [null, 'x', 42, without('items'), without('lanes'), without('columns'), view({ columns: 'x' })]) {
        assert.equal(asRoadmapView(input), null)
      }
    }],
    ['[R1-T16] R-2: an item whose column is not in the view\'s columns is kept in items', () => {
      const data = view()
      itemsOf(data).push({ ...itemsOf(data)[0], id: 'Z1', column: 'someday' })
      const result = asRoadmapView(data)
      assert.ok(result)
      assert.equal(result.items.find((entry) => entry.id === 'Z1')?.column, 'someday')
      assert.equal(result.items.length, itemsOf(data).length)
    }],
    ['[R1-T17] R-2: asRoadmapList keeps valid entries and valid:false entries with their problems', () => {
      const problems = [{ path: 'roadmap.json', reason: 'unreadable', message: 'not JSON' }]
      const result = asRoadmapList([listEntry(), { epic: 'checkout-v2', slug: 'legacy-plan', valid: false, problems }])
      assert.ok(result)
      assert.deepEqual(result.map((entry) => entry.slug), ['release-2', 'legacy-plan'])
      assert.equal(result[1].valid, false)
      assert.deepEqual(result[1].valid === false ? result[1].problems : null, problems)
    }],
    ['[R1-T18] R-2: asRoadmapList drops entries without a string epic and slug', () => {
      const noSlug = listEntry(); delete noSlug.slug
      const result = asRoadmapList([listEntry(), noSlug, listEntry({ epic: 7 })])
      assert.deepEqual(result?.map((entry) => entry.slug), ['release-2'])
    }],
    ['[R1-T19] R-2: asRoadmapList returns null for a non-array and [] for an empty array', () => {
      assert.equal(asRoadmapList({}), null)
      assert.equal(asRoadmapList('x'), null)
      assert.deepEqual(asRoadmapList([]), [])
    }],
    ['[R1-T20] R-2: asRoadmapLog passes entries through in order', () => {
      const entry = (seq: number): Rec => ({ seq, at: null, by: 'cfab-planner', summary: `s${seq}`, changes: [], items: [], docs: [], absorbed: [], status_snapshot: {} })
      const result = asRoadmapLog({ total: 3, entries: [entry(3), entry(2), entry(1)] })
      assert.equal(result?.total, 3)
      assert.deepEqual(result?.entries.map((e) => e.seq), [3, 2, 1])
    }],
    ['[R1-T21] R-2: asRoadmapLog returns null without an entries array', () => {
      assert.equal(asRoadmapLog({ total: 3 }), null)
      assert.equal(asRoadmapLog({ total: 3, entries: 'x' }), null)
    }],
    ['[R1-T22] R-2: asRoadmapItems gives items and issues from show feature data', () => {
      const result = asRoadmapItems({ slug: 'cart-promotions', roadmap_items: [featureEntry()], roadmap_issues: [{ roadmap: 'legacy-plan', reason: 'unreadable' }] })
      assert.deepEqual(result?.items.map((entry) => [entry.item, entry.column]), [['C2', 'now']])
      assert.deepEqual(result?.issues.map((entry) => entry.roadmap), ['legacy-plan'])
    }],
    ['[R1-T23] R-2: asRoadmapItems reads a missing roadmap_issues as []', () => {
      const result = asRoadmapItems({ roadmap_items: [featureEntry()] })
      assert.deepEqual(result?.issues, [])
      assert.equal(result?.items.length, 1)
    }],
    ['[R1-T24] R-2: asRoadmapItems returns null without a roadmap_items array', () => {
      assert.equal(asRoadmapItems({ slug: 'f' }), null)
      assert.equal(asRoadmapItems({ roadmap_items: 'x' }), null)
    }],
    ['[R1-T25] R-2: an item entry without column narrows to column null', () => {
      const entry = featureEntry(); delete entry.column
      const result = asRoadmapItems({ roadmap_items: [entry] })?.items[0]
      assert.ok(result)
      assert.equal(result.column, null)
      assert.deepEqual([result.roadmap, result.item, result.title, result.lane, result.lane_name, result.horizon, result.status],
        ['release-2', 'C2', 'Promotions', 'cart', 'Cart', 'now', 'ready_to_run'])
    }],
    ['[R1-T26] R-2: the shape helpers do not change their input', () => {
      const data = view()
      delete data.summary
      delete data.asks
      const before = clone(data)
      asRoadmapView(data)
      assert.deepEqual(data, before)
    }],
    ['[R1-X1] R-2: asRoadmapProblems keeps a cycle, defaults a missing reason and drops non-objects', () => {
      assert.deepEqual(asRoadmapProblems([{ path: 'items[0]', reason: 'dependency_cycle', message: 'm', cycle: ['A', 'B'] }, 'x', { message: 'n' }]), [
        { path: 'items[0]', reason: 'dependency_cycle', message: 'm', cycle: ['A', 'B'] },
        { path: '', reason: 'invalid', message: 'n' }
      ])
      assert.deepEqual(asRoadmapProblems('x'), [])
    }],
    ['[R1-X2] R-2: the status and column lists hold the contract values in display order', () => {
      assert.deepEqual(ROADMAP_ITEM_STATUSES, ['landed', 'ready_to_run', 'in_planning', 'startable', 'waiting', 'idea', 'parked'])
      assert.deepEqual([...ROADMAP_ITEM_STATUSES], [...ROADMAP_STATUSES])
      assert.deepEqual(ROADMAP_COLUMNS, ['landed', 'now', 'next', 'after', 'later'])
      const items = asRoadmapItems({ roadmap_items: [featureEntry({ column: 'later' }), featureEntry({ column: 'someday' })] })
      assert.deepEqual(items?.items.map((entry) => entry.column), ['later', null])
    }]
  ]
}

interface SpawnCall { argv: string[]; options: SpawnCliOptions }

function gate(): { promise: Promise<void>; open: () => void } {
  let open = (): void => {}
  const promise = new Promise<void>((resolve) => { open = resolve })
  return { promise, open }
}

/** A `CliInvoker` whose spawn records every call; `setup` spawns wait for `hold` when one is given. */
function recordingInvoker(options: { hold?: Promise<void>; cfabDir?: string } = {}): { invoker: CliInvoker; calls: SpawnCall[] } {
  const calls: SpawnCall[] = []
  const spawn = async (argv: string[], spawnOptions: SpawnCliOptions = {}): Promise<SpawnResult> => {
    calls.push({ argv, options: spawnOptions })
    if (argv[0] === 'setup' && options.hold) await options.hold
    return { stdout: JSON.stringify({ ok: true, verb: argv.slice(0, 2).join(' '), data: [] }), stderr: '', exitCode: 0 }
  }
  const invoker = new CliInvoker({ getCfabDir: async () => options.cfabDir ?? '/tmp/store-a', spawn })
  return { invoker, calls }
}

function failure(code: string | undefined, details?: Rec, message?: string, verb = 'show roadmap'): DataResult<unknown> {
  const result: DataResult<unknown> = { ok: false, verb, data: null }
  if (code !== undefined) result.code = code as DataResult<unknown>['code']
  if (message !== undefined) result.message = message
  if (details !== undefined) result.details = details
  return result
}

function step2Checks(): Definition[] {
  const badName = { reason: 'bad_name' }
  return [
    ['[R2-T1] R-1: listRoadmaps spawns its exact argv with the resolved store and a 10000 ms timeout', async () => {
      const { invoker, calls } = recordingInvoker()
      await invoker.listRoadmaps()
      assert.equal(calls.length, 1)
      assert.deepEqual(calls[0].argv, ['list', 'roadmaps'])
      assert.equal(calls[0].options.cfabDir, '/tmp/store-a')
      assert.equal(calls[0].options.timeoutMs, 10000)
    }],
    ['[R2-T2] R-1: showRoadmap spawns its exact argv', async () => {
      const { invoker, calls } = recordingInvoker()
      await invoker.showRoadmap('checkout-v2', 'release-2')
      assert.equal(calls.length, 1)
      assert.deepEqual(calls[0].argv, ['show', 'roadmap', 'checkout-v2', 'release-2'])
      assert.deepEqual([calls[0].options.timeoutMs, calls[0].options.cfabDir], [10000, '/tmp/store-a'])
    }],
    ['[R2-T3] R-1: showRoadmapLog spawns its exact argv', async () => {
      const { invoker, calls } = recordingInvoker()
      await invoker.showRoadmapLog('checkout-v2', 'release-2')
      assert.deepEqual(calls.map((call) => call.argv), [['show', 'roadmap-log', 'checkout-v2', 'release-2']])
      assert.equal(calls[0].options.timeoutMs, 10000)
    }],
    ['[R2-T4] R-1: showFeature spawns its exact argv', async () => {
      const { invoker, calls } = recordingInvoker()
      await invoker.showFeature('checkout-v2', 'cart-promotions')
      assert.deepEqual(calls.map((call) => call.argv), [['show', 'feature', 'checkout-v2', 'cart-promotions']])
      assert.equal(calls[0].options.timeoutMs, 10000)
    }],
    ['[R2-T5] R-1: a read made while a mutation is held spawns at once', async () => {
      const held = gate()
      const { invoker, calls } = recordingInvoker({ hold: held.promise })
      let mutationDone = false
      const mutation = invoker.runSetup().then(() => { mutationDone = true })
      await new Promise((resolve) => setTimeout(resolve, 5))
      assert.deepEqual(calls.map((call) => call.argv[0]), ['setup'])
      const read = await invoker.showRoadmap('checkout-v2', 'release-2')
      assert.equal(calls.length, 2)
      assert.deepEqual(calls[1].argv, ['show', 'roadmap', 'checkout-v2', 'release-2'])
      assert.equal(read.ok, true)
      assert.equal(mutationDone, false)
      held.open()
      await mutation
    }],
    ['[R2-T6] R-1: a bad epic argument spawns nothing and answers bad_name', async () => {
      const { invoker, calls } = recordingInvoker()
      for (const epic of ['', '..', 'a/b', '-x', '--help', 'a b']) {
        const result = await invoker.showRoadmap(epic, 'release-2')
        assert.deepEqual({ ok: result.ok, verb: result.verb, data: result.data, code: result.code, details: result.details },
          { ok: false, verb: 'show roadmap', data: null, code: 'VALIDATION_ERROR', details: badName }, epic)
        assert.ok(result.message?.startsWith('Invalid '), result.message)
      }
      assert.equal(calls.length, 0)
    }],
    ['[R2-T7] R-1: a bad roadmap slug never reaches spawn', async () => {
      const { invoker, calls } = recordingInvoker()
      const results = [
        await invoker.showRoadmap('checkout-v2', 'Release-2'),
        await invoker.showRoadmap('checkout-v2', 'a'.repeat(65)),
        await invoker.showRoadmapLog('checkout-v2', 'Release-2')
      ]
      assert.equal(calls.length, 0)
      for (const result of results) assert.deepEqual([result.code, result.details], ['VALIDATION_ERROR', badName])
    }],
    ['[R2-T8] R-1: a bad feature argument spawns nothing', async () => {
      const { invoker, calls } = recordingInvoker()
      const result = await invoker.showFeature('checkout-v2', '-x')
      assert.equal(calls.length, 0)
      assert.deepEqual([result.verb, result.code, result.details], ['show feature', 'VALIDATION_ERROR', badName])
    }],
    ['[R2-T9] R-1: toDataResult carries details from an error envelope', () => {
      const stdout = JSON.stringify({ ok: false, verb: 'show roadmap', error: { code: 'VALIDATION_ERROR', message: 'unknown roadmap', details: { available_roadmaps: ['a'] } } })
      const result = toDataResult(({ stdout, stderr: '', exitCode: 1 }), 'show roadmap')
      assert.deepEqual([result.ok, result.code, result.details], [false, 'VALIDATION_ERROR', { available_roadmaps: ['a'] }])
    }],
    ['[R2-T10] R-1: toDataResult gives PARSE_ERROR with details.stdout for non-JSON stdout at exit 0', () => {
      const result = toDataResult({ stdout: 'not json', stderr: '', exitCode: 0 }, 'list roadmaps')
      assert.deepEqual([result.ok, result.code], [false, 'PARSE_ERROR'])
      assert.equal(result.details?.stdout, 'not json')
    }],
    ['[R2-T11] R-1: toDataResult on success carries no details', () => {
      const result = toDataResult({ stdout: JSON.stringify({ ok: true, verb: 'list roadmaps', data: [] }), stderr: '', exitCode: 0 }, 'list roadmaps')
      assert.deepEqual([result.ok, result.data], [true, []])
      assert.equal(result.details, undefined)
    }],
    ['[R2-T12] R-4: toRoadmapRead gives ok when the data narrows', () => {
      const entry = listEntry()
      const read = toRoadmapRead({ ok: true, verb: 'list roadmaps', data: [entry] }, asRoadmapList)
      assert.deepEqual(read, { state: 'ok', data: [entry] })
    }],
    ['[R2-T13] R-4: toRoadmapRead gives error naming the verb when ok data narrows to null', () => {
      const read = toRoadmapRead({ ok: true, verb: 'show roadmap', data: 42 }, asRoadmapView)
      assert.equal(read.state, 'error')
      const message = read.state === 'error' ? read.message : ''
      assert.ok(message.includes('show roadmap') && message.includes('in a shape this desktop does not know'), message)
    }],
    ['[R2-T14] R-4: UNKNOWN_VERB and USAGE_ERROR give unavailable', () => {
      assert.equal(toRoadmapRead(failure('UNKNOWN_VERB'), asRoadmapView).state, 'unavailable')
      assert.equal(toRoadmapRead(failure('USAGE_ERROR'), asRoadmapView).state, 'unavailable')
    }],
    ['[R2-T15] R-4: available_roadmaps gives not_found with availableKind roadmaps', () => {
      assert.deepEqual(toRoadmapRead(failure('VALIDATION_ERROR', { available_roadmaps: ['ops-backlog', 'release-2'] }), asRoadmapView),
        { state: 'not_found', available: ['ops-backlog', 'release-2'], availableKind: 'roadmaps' })
    }],
    ['[R2-T16] R-4: available_epics gives not_found with availableKind epics', () => {
      assert.deepEqual(toRoadmapRead(failure('VALIDATION_ERROR', { available_epics: ['checkout-v2'] }), asRoadmapView),
        { state: 'not_found', available: ['checkout-v2'], availableKind: 'epics' })
    }],
    ['[R2-T17] R-4: available_features gives not_found with availableKind features', () => {
      assert.deepEqual(toRoadmapRead(failure('VALIDATION_ERROR', { available_features: ['cart-sync', 'cart-wishlist'] }), asRoadmapItems),
        { state: 'not_found', available: ['cart-sync', 'cart-wishlist'], availableKind: 'features' })
    }],
    ['[R2-T18] R-4: a bad_name refusal gives not_found with no list', () => {
      assert.deepEqual(toRoadmapRead(failure('VALIDATION_ERROR', { reason: 'bad_name' }), asRoadmapView),
        { state: 'not_found', available: [], availableKind: null })
    }],
    ['[R2-T19] R-4: a VALIDATION_ERROR without an available list or bad_name gives error', () => {
      assert.deepEqual(toRoadmapRead(failure('VALIDATION_ERROR', {}, 'bad option'), asRoadmapView), { state: 'error', message: 'bad option' })
      assert.equal(toRoadmapRead(failure('VALIDATION_ERROR'), asRoadmapView).state, 'error')
    }],
    ['[R2-T20] R-4: an available list that is not an array does not give not_found', () => {
      assert.equal(toRoadmapRead(failure('VALIDATION_ERROR', { available_roadmaps: 'release-2' }), asRoadmapView).state, 'error')
    }],
    ['[R2-T21] R-4: INTEGRITY_ERROR with problems gives invalid with those problems', () => {
      const problems = [{ path: 'roadmap.json', reason: 'unknown_lane', message: 'item C9 names lane nowhere' }]
      assert.deepEqual(toRoadmapRead(failure('INTEGRITY_ERROR', { problems }), asRoadmapView), { state: 'invalid', problems })
    }],
    ['[R2-T22] R-4: INTEGRITY_ERROR log_unreadable without problems gives one problem', () => {
      assert.deepEqual(toRoadmapRead(failure('INTEGRITY_ERROR', { reason: 'log_unreadable' }, 'log.json is not valid JSON'), asRoadmapLog),
        { state: 'invalid', problems: [{ path: '', reason: 'log_unreadable', message: 'log.json is not valid JSON' }] })
    }],
    ['[R2-T23] R-4: INTEGRITY_ERROR with no details gives one problem with reason invalid', () => {
      assert.deepEqual(toRoadmapRead(failure('INTEGRITY_ERROR', undefined, 'broken'), asRoadmapView),
        { state: 'invalid', problems: [{ path: '', reason: 'invalid', message: 'broken' }] })
    }],
    ['[R2-T24] R-4: SPAWN_TIMEOUT and PARSE_ERROR give error with their messages', () => {
      assert.deepEqual(toRoadmapRead(failure('SPAWN_TIMEOUT', undefined, 'timed out'), asRoadmapView), { state: 'error', message: 'timed out' })
      assert.deepEqual(toRoadmapRead(failure('PARSE_ERROR', undefined, 'not JSON'), asRoadmapView), { state: 'error', message: 'not JSON' })
    }],
    ['[R2-T25] R-4: toRoadmapRead never throws on a result with no code and no message', () => {
      const read = toRoadmapRead(failure(undefined), asRoadmapView)
      assert.equal(read.state, 'error')
      assert.equal(typeof (read.state === 'error' ? read.message : null), 'string')
    }],
    ['[R2-X1] R-1: a roadmap read is unavailable only on a missing verb, never on a crash or a failed spawn', async () => {
      const answering = (raw: SpawnResult): CliInvoker =>
        new CliInvoker({ getCfabDir: async () => '/tmp/store-a', spawn: async () => raw })
      const usage = await answering({ stdout: '', stderr: "Error: No such command 'roadmaps'.", exitCode: 2 }).listRoadmaps()
      assert.equal(toRoadmapRead(usage, asRoadmapList).state, 'unavailable')
      const crash = await answering({ stdout: '', stderr: 'Traceback (most recent call last):\nKeyError: x', exitCode: 1 }).showRoadmap('checkout-v2', 'release-2')
      assert.equal(crash.code, 'IO_ERROR')
      assert.equal(toRoadmapRead(crash, asRoadmapView).state, 'error')
      const spawnFailed = await answering({ stdout: '', stderr: 'spawn cfab ENOENT', exitCode: -1 }).listRoadmaps()
      assert.deepEqual([spawnFailed.code, spawnFailed.details?.exitCode], ['IO_ERROR', -1])
      const enveloped = await answering({ stdout: JSON.stringify({ ok: false, verb: 'list', error: { code: 'USAGE_ERROR', message: 'm' } }), stderr: '', exitCode: 5 }).listRoadmaps()
      assert.equal(enveloped.code, 'USAGE_ERROR')
      const verb = await answering({ stdout: JSON.stringify({ ok: false, verb: 'list', error: { code: 'UNKNOWN_VERB', message: 'm' } }), stderr: '', exitCode: 3 }).listRoadmaps()
      assert.equal(toRoadmapRead(verb, asRoadmapList).state, 'unavailable')
    }],
    ['[R2-X2] R-3: a crashed read leaves roadmaps available, so the next read spawns again', async () => {
      let calls = 0
      const spawn = async (): Promise<SpawnResult> => {
        calls += 1
        return calls === 1
          ? { stdout: '', stderr: 'Traceback (most recent call last):\nKeyError: x', exitCode: 1 }
          : { stdout: JSON.stringify({ ok: true, verb: 'list roadmaps', data: [] }), stderr: '', exitCode: 0 }
      }
      const source = new CliInvoker({ getCfabDir: async () => '/tmp/store-a', spawn })
      const reader = new RoadmapReader({ getCfabDir: async () => '/tmp/store-a', source, readRuns: async () => ({ runs: [] }) })
      assert.equal((await reader.getRoadmaps()).state, 'error')
      assert.equal((await reader.getRoadmaps()).state, 'ok')
      assert.equal(calls, 2)
    }]
  ]
}

const SKIP_DETAIL = 'this cfab has no roadmap verbs; run with --cli <a cfab built from cfab-v2/epic-roadmaps>'

function step3Checks(): Definition[] {
  const passing = (n: number): HarnessCheckResult[] =>
    Array.from({ length: n }, (_, i) => ({ id: `C${i + 1}`, description: `check ${i + 1}`, pass: true }))
  return [
    ['[R3-T8] R-27: a list roadmaps answer of UNKNOWN_VERB gives seven skipped passes', () => {
      const skipped = skippedRoadmapChecks(failure('UNKNOWN_VERB', undefined, 'Unknown verb', 'list roadmaps'))
      assert.ok(skipped)
      assert.equal(skipped.length, 7)
      skipped.forEach((check, index) => {
        assert.ok(check.id.startsWith(`C${15 + index}`), check.id)
        assert.deepEqual([check.pass, check.skipped, check.detail], [true, true, SKIP_DETAIL])
      })
    }],
    ['[R3-T9] R-27: a list roadmaps answer of USAGE_ERROR also gives seven skips', () => {
      const skipped = skippedRoadmapChecks(failure('USAGE_ERROR', undefined, 'No such command', 'list roadmaps'))
      assert.equal(skipped?.length, 7)
      for (const check of skipped ?? []) assert.deepEqual([check.pass, check.skipped], [true, true])
    }],
    ['[R3-T10] R-27: an ok answer or any other error is never turned into skips', () => {
      assert.equal(skippedRoadmapChecks({ ok: true, verb: 'list roadmaps', data: [] }), null)
      assert.equal(skippedRoadmapChecks(failure('SPAWN_TIMEOUT', undefined, 'timed out', 'list roadmaps')), null)
    }],
    ['[R3-T11] R-27: skips keep allPassed true and a real failure still fails it', () => {
      const skipped = skippedRoadmapChecks(failure('UNKNOWN_VERB', undefined, 'x', 'list roadmaps')) ?? []
      const checks = [...passing(14), ...skipped]
      assert.equal(allChecksPassed(checks), true)
      checks[2] = { ...checks[2], pass: false }
      assert.equal(allChecksPassed(checks), false)
    }],
    ['[R3-T12] R-27: the runner\'s summary counts skips apart from passes', () => {
      const skipped = skippedRoadmapChecks(failure('UNKNOWN_VERB', undefined, 'x', 'list roadmaps')) ?? []
      const checks = [...passing(14), ...skipped]
      assert.equal(harnessSummaryLine(checks), '14/21 checks passed (7 skipped)')
      for (const check of skipped) {
        const lines = harnessCheckLines(check)
        assert.equal(lines.length, 1)
        assert.ok(lines[0].startsWith('[SKIP]') && lines[0].endsWith(SKIP_DETAIL), lines[0])
      }
    }],
    ['[R3-X2] R-27: the exported skip detail is the text the skipped checks carry', () => {
      assert.equal(ROADMAP_SKIP_DETAIL, SKIP_DETAIL)
    }],
    ['[R3-X1] R-27: a passing check prints one line, and a failing or verbose one adds its detail', () => {
      const check: HarnessCheckResult = { id: 'C1', description: 'd', pass: true, detail: 'x' }
      assert.deepEqual(harnessCheckLines(check), ['[PASS] C1 -- d'])
      assert.deepEqual(harnessCheckLines(check, true), ['[PASS] C1 -- d', '         x'])
      assert.deepEqual(harnessCheckLines({ ...check, pass: false }), ['[FAIL] C1 -- d', '         x'])
      assert.equal(harnessSummaryLine([check, { ...check, pass: false }]), '1/2 checks passed (0 skipped)')
    }]
  ]
}

type SourceMethod = keyof RoadmapViewSource

interface HeldCall {
  method: SourceMethod
  args: string[]
  release: (result?: DataResult<unknown>) => void
  reject: (error: Error) => void
}

function okResult(verb: string, data: unknown): DataResult<unknown> {
  return { ok: true, verb, data }
}

function defaultAnswer(method: SourceMethod, args: string[]): DataResult<unknown> {
  switch (method) {
    case 'listRoadmaps': return okResult('list roadmaps', [listEntry()])
    case 'showRoadmap': return okResult('show roadmap', view({ epic: args[0], slug: args[1] }))
    case 'showRoadmapLog': return okResult('show roadmap-log', { total: 0, entries: [] })
    case 'showFeature': return okResult('show feature', { slug: args[1], roadmap_items: [], roadmap_issues: [] })
  }
}

/** A stand-in source whose calls stay pending until released, recording each call. */
function heldSource(answer: (method: SourceMethod, args: string[]) => DataResult<unknown> = defaultAnswer): {
  source: RoadmapViewSource
  calls: HeldCall[]
} {
  const calls: HeldCall[] = []
  const make = (method: SourceMethod) => (...args: string[]): Promise<DataResult<unknown>> =>
    new Promise((resolve, reject) => {
      calls.push({ method, args, release: (result) => resolve(result ?? answer(method, args)), reject })
    })
  const source: RoadmapViewSource = {
    listRoadmaps: make('listRoadmaps'),
    showRoadmap: make('showRoadmap'),
    showRoadmapLog: make('showRoadmapLog'),
    showFeature: make('showFeature')
  }
  return { source, calls }
}

/** A stand-in source that answers at once, recording each call. */
function answeringSource(answer: (method: SourceMethod, args: string[]) => DataResult<unknown> = defaultAnswer): {
  source: RoadmapViewSource
  calls: { method: SourceMethod; args: string[] }[]
} {
  const calls: { method: SourceMethod; args: string[] }[] = []
  const make = (method: SourceMethod) => async (...args: string[]): Promise<DataResult<unknown>> => {
    calls.push({ method, args })
    return answer(method, args)
  }
  return {
    source: { listRoadmaps: make('listRoadmaps'), showRoadmap: make('showRoadmap'), showRoadmapLog: make('showRoadmapLog'), showFeature: make('showFeature') },
    calls
  }
}

async function tempStore(): Promise<string> {
  const dir = await mkdtemp(join(tmpdir(), 'cfab-roadmap-'))
  TEMP_DIRS.push(dir)
  return dir
}

/** Writes `factory/runs/<id>/run-state.json` under a temporary store; `undefined` leaves the status out. */
async function runsDir(states: Record<string, string | undefined>): Promise<{ dir: string; set: (id: string, status: string | undefined) => Promise<void> }> {
  const dir = await tempStore()
  const set = async (id: string, status: string | undefined): Promise<void> => {
    const runDir = join(dir, 'factory', 'runs', id)
    await mkdir(runDir, { recursive: true })
    const state: Rec = { run_id: id, project_name: 'atlas-portal', phase: 'execute', last_heartbeat_at: new Date().toISOString() }
    if (status !== undefined) state.status = status
    await writeFile(join(runDir, 'run-state.json'), JSON.stringify(state))
  }
  for (const [id, status] of Object.entries(states)) await set(id, status)
  return { dir, set }
}

function reader(source: RoadmapViewSource | undefined, dir: string | (() => string), readRuns = getRuns): RoadmapReader {
  return new RoadmapReader({ getCfabDir: async () => (typeof dir === 'string' ? dir : dir()), source, readRuns })
}

async function tick(ms = 5): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, ms))
}

function step4Checks(): Definition[] {
  const unknownVerb = (method: SourceMethod): DataResult<unknown> => failure('UNKNOWN_VERB', undefined, 'Unknown verb', method)
  return [
    ['[R4-T1] R-3: two concurrent reads of one key share one source call', async () => {
      const held = heldSource()
      const r = reader(held.source, '/tmp/s1')
      const first = r.getRoadmap('e', 's')
      const second = r.getRoadmap('e', 's')
      await tick()
      held.calls.forEach((call) => call.release())
      const [a, b] = await Promise.all([first, second])
      assert.equal(held.calls.length, 1)
      assert.equal(a.state, 'ok')
      assert.deepEqual(a, b)
    }],
    ['[R4-T2] R-3: different keys make separate source calls', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      await r.getRoadmap('e', 's')
      await r.getRoadmap('e', 't')
      assert.deepEqual(src.calls.map((call) => call.args[1]), ['s', 't'])
    }],
    ['[R4-T3] R-3: a stored result is a hit for the next call', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      const first = await r.getRoadmap('e', 's')
      const second = await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 1)
      assert.deepEqual(second, first)
    }],
    ['[R4-T4] R-3: a read held across a drop is still returned to its waiting caller', async () => {
      const held = heldSource()
      const r = reader(held.source, '/tmp/s1')
      const pending = r.getRoadmap('e', 's')
      await tick()
      r.dropForTopic('planning/e')
      held.calls[0].release()
      const read = await pending
      assert.equal(read.state, 'ok')
      assert.equal(read.state === 'ok' ? read.data.slug : null, 's')
    }],
    ['[R4-T5] R-3: a result that arrives after a drop is not stored', async () => {
      const held = heldSource()
      const r = reader(held.source, '/tmp/s1')
      const pending = r.getRoadmap('e', 's')
      await tick()
      r.dropForTopic('planning/e')
      held.calls[0].release()
      await pending
      const next = r.getRoadmap('e', 's')
      await tick()
      assert.equal(held.calls.length, 2)
      held.calls[1].release()
      await next
    }],
    ['[R4-T6] R-3: a call made after a drop and before the release starts its own source call', async () => {
      const held = heldSource()
      const r = reader(held.source, '/tmp/s1')
      const first = r.getRoadmap('e', 's')
      await tick()
      r.dropForTopic('planning/e')
      const second = r.getRoadmap('e', 's')
      await tick()
      assert.equal(held.calls.length, 2)
      held.calls.forEach((call) => call.release())
      await Promise.all([first, second])
    }],
    ['[R4-T7] R-3: list roadmaps survives an epic topic and is dropped by planning/*', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      await r.getRoadmaps()
      r.dropForTopic('planning/e')
      await r.getRoadmaps()
      assert.equal(src.calls.length, 1)
      r.dropForTopic('planning/*')
      await r.getRoadmaps()
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T8] R-3: show roadmap e s is dropped by planning/e', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      await r.getRoadmap('e', 's')
      r.dropForTopic('planning/e')
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T9] R-3: show roadmap e s is dropped by its roadmap folder topic', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      await r.getRoadmap('e', 's')
      r.dropForTopic('planning/e/roadmaps/s/*')
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T10] R-3: show roadmap e s survives other epics, other roadmaps and planning/*', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      await r.getRoadmap('e', 's')
      for (const topic of ['planning/f', 'planning/e/roadmaps/t/*', 'planning/*']) r.dropForTopic(topic)
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 1)
    }],
    ['[R4-T11] R-3: show roadmap-log e s is dropped by its roadmap folder topic and survives planning/e', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      await r.getRoadmapLog('e', 's')
      r.dropForTopic('planning/e')
      await r.getRoadmapLog('e', 's')
      assert.equal(src.calls.length, 1)
      r.dropForTopic('planning/e/roadmaps/s/*')
      await r.getRoadmapLog('e', 's')
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T12] R-3: show feature e f is dropped by planning/e and by its feature folder topic', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      await r.getFeatureRoadmapItems('e', 'f')
      r.dropForTopic('planning/e')
      await r.getFeatureRoadmapItems('e', 'f')
      assert.equal(src.calls.length, 2)
      r.dropForTopic('planning/e/features/f/*')
      await r.getFeatureRoadmapItems('e', 'f')
      assert.equal(src.calls.length, 3)
    }],
    ['[R4-T13] R-3: show feature e f survives another feature\'s topic', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      await r.getFeatureRoadmapItems('e', 'f')
      r.dropForTopic('planning/e/features/g/*')
      await r.getFeatureRoadmapItems('e', 'f')
      assert.equal(src.calls.length, 1)
    }],
    ['[R4-T14] R-3: dropAll drops every entry', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      const all = async (): Promise<void> => {
        await r.getRoadmaps(); await r.getRoadmap('e', 's'); await r.getRoadmapLog('e', 's'); await r.getFeatureRoadmapItems('e', 'f')
      }
      await all()
      assert.equal(src.calls.length, 4)
      r.dropAll()
      await all()
      assert.equal(src.calls.length, 8)
    }],
    ['[R4-T15] R-3: a running run\'s heartbeat gives no new source call', async () => {
      const runs = await runsDir({ A: 'running' })
      const src = answeringSource()
      const r = reader(src.source, runs.dir)
      await r.getRoadmap('e', 's')
      await runs.set('A', 'running')
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 1)
    }],
    ['[R4-T16] R-3: a run that completes gives one new source call', async () => {
      const runs = await runsDir({ A: 'running' })
      const src = answeringSource()
      const r = reader(src.source, runs.dir)
      await r.getRoadmap('e', 's')
      await runs.set('A', 'completed')
      await r.getRoadmap('e', 's')
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T17] R-3: completed_with_findings counts as unfinished', async () => {
      const runs = await runsDir({ B: 'completed_with_findings' })
      const src = answeringSource()
      const r = reader(src.source, runs.dir)
      await r.getRoadmap('e', 's')
      await runs.set('B', 'completed')
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T18] R-3: a run with no status or the status "bogus" counts as unfinished', async () => {
      const runs = await runsDir({ C: undefined, D: 'bogus' })
      const src = answeringSource()
      const r = reader(src.source, runs.dir)
      await r.getRoadmap('e', 's')
      await runs.set('C', 'completed')
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 2)
      await runs.set('D', 'failed')
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 3)
    }],
    ['[R4-T19] R-3: a new unfinished run directory gives one new call and a new finished one gives none', async () => {
      const runs = await runsDir({ A: 'running' })
      const src = answeringSource()
      const r = reader(src.source, runs.dir)
      await r.getRoadmap('e', 's')
      await runs.set('E', 'cancelled')
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 1)
      await runs.set('F', 'running')
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T20] R-3: a missing runs folder reads as the empty run set', async () => {
      const dir = await tempStore()
      const src = answeringSource()
      const r = reader(src.source, dir)
      const first = await r.getRoadmap('e', 's')
      const second = await r.getRoadmap('e', 's')
      assert.deepEqual([first.state, second.state], ['ok', 'ok'])
      assert.equal(src.calls.length, 1)
    }],
    ['[R4-T21] R-3: concurrent getRoadmap calls share one run scan', async () => {
      let scans = 0
      const held = heldSource()
      const r = reader(held.source, '/tmp/s1', async (dir) => { scans += 1; return getRuns(dir) })
      const pending = [r.getRoadmap('e', 's'), r.getRoadmap('e', 's')]
      await tick()
      held.calls.forEach((call) => call.release())
      await Promise.all(pending)
      assert.equal(scans, 1)
    }],
    ['[R4-T22] R-3: at most four source calls run at once and the rest wait in FIFO order', async () => {
      const held = heldSource()
      const r = reader(held.source, '/tmp/s1')
      const pending = ['s1', 's2', 's3', 's4', 's5', 's6'].map((slug) => r.getRoadmap('e', slug))
      await tick()
      assert.deepEqual(held.calls.map((call) => call.args[1]), ['s1', 's2', 's3', 's4'])
      held.calls[0].release()
      await tick()
      assert.deepEqual(held.calls.map((call) => call.args[1]), ['s1', 's2', 's3', 's4', 's5'])
      held.calls[1].release()
      await tick()
      assert.deepEqual(held.calls.map((call) => call.args[1]), ['s1', 's2', 's3', 's4', 's5', 's6'])
      held.calls.forEach((call) => call.release())
      await Promise.all(pending)
    }],
    ['[R4-T23] R-3: a rejected source call frees its slot and does not stay in flight', async () => {
      const held = heldSource()
      const r = reader(held.source, '/tmp/s1')
      const pending = ['s1', 's2', 's3', 's4', 's5'].map((slug) => r.getRoadmap('e', slug))
      await tick()
      held.calls[0].reject(new Error('boom'))
      const first = await pending[0]
      assert.equal(first.state, 'error')
      await tick()
      assert.equal(held.calls[4]?.args[1], 's5')
      held.calls.forEach((call, index) => { if (index > 0) call.release() })
      await Promise.all(pending.slice(1))
      const again = r.getRoadmap('e', 's1')
      await tick()
      assert.equal(held.calls.filter((call) => call.args[1] === 's1').length, 2)
      held.calls[5].release()
      await again
    }],
    ['[R4-T24] R-3: a changed store directory gives a new call for the same argv', async () => {
      let dir = '/tmp/s1'
      const src = answeringSource()
      const r = reader(src.source, () => dir)
      await r.getRoadmap('e', 's')
      dir = '/tmp/s2'
      await r.getRoadmap('e', 's')
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T25] R-3: without a source every read is unavailable', async () => {
      const store = new StoreReader({ getCfabDir: async () => '/tmp/s1' })
      const reads = [await store.getRoadmaps(), await store.getRoadmap('e', 's'), await store.getRoadmapLog('e', 's'), await store.getFeatureRoadmapItems('e', 'f')]
      assert.deepEqual(reads.map((read) => read.state), ['unavailable', 'unavailable', 'unavailable', 'unavailable'])
    }],
    ['[R4-T26] R-4: after list roadmaps answers UNKNOWN_VERB the other reads answer unavailable without calling the source', async () => {
      const src = answeringSource(unknownVerb)
      const r = reader(src.source, '/tmp/s1')
      assert.equal((await r.getRoadmaps()).state, 'unavailable')
      const reads = [await r.getRoadmap('e', 's'), await r.getRoadmapLog('e', 's'), await r.getFeatureRoadmapItems('e', 'f')]
      assert.deepEqual(reads.map((read) => read.state), ['unavailable', 'unavailable', 'unavailable'])
      assert.equal(src.calls.length, 1)
    }],
    ['[R4-T27] R-4: dropAll resets availability so the next read calls the source again', async () => {
      const src = answeringSource(unknownVerb)
      const r = reader(src.source, '/tmp/s1')
      await r.getRoadmaps()
      r.dropAll()
      await r.getRoadmaps()
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T28] R-4: availability is kept per store directory', async () => {
      let dir = '/tmp/s1'
      const src = answeringSource(unknownVerb)
      const r = reader(src.source, () => dir)
      await r.getRoadmaps()
      dir = '/tmp/s2'
      await r.getRoadmaps()
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T29] R-4: show feature data without roadmap_items gives unavailable', async () => {
      const src = answeringSource(() => okResult('show feature', { slug: 'f' }))
      const read = await reader(src.source, '/tmp/s1').getFeatureRoadmapItems('e', 'f')
      assert.equal(read.state, 'unavailable')
    }],
    ['[R4-T30] R-4: an unavailable show feature never makes the directory unavailable', async () => {
      const src = answeringSource((method, args) => (method === 'showFeature' ? okResult('show feature', { slug: 'f' }) : defaultAnswer(method, args)))
      const r = reader(src.source, '/tmp/s1')
      assert.equal((await r.getFeatureRoadmapItems('e', 'f')).state, 'unavailable')
      await r.getRoadmap('e', 's')
      assert.ok(src.calls.some((call) => call.method === 'showRoadmap'))
    }],
    ['[R4-T31] R-4: show feature with available_features gives not_found', async () => {
      const src = answeringSource(() => failure('VALIDATION_ERROR', { available_features: ['cart-sync'] }, 'unknown feature', 'show feature'))
      const read = await reader(src.source, '/tmp/s1').getFeatureRoadmapItems('e', 'nope')
      assert.deepEqual(read, { state: 'not_found', available: ['cart-sync'], availableKind: 'features' })
    }],
    ['[R4-T32] R-4: a bad argument gives not_found with no source call', async () => {
      const src = answeringSource()
      const r = reader(src.source, '/tmp/s1')
      const reads = [await r.getRoadmap('..', 's'), await r.getRoadmapLog('e', 'Bad'), await r.getFeatureRoadmapItems('e', '-x')]
      for (const read of reads) assert.deepEqual(read, { state: 'not_found', available: [], availableKind: null })
      assert.equal(src.calls.length, 0)
    }],
    ['[R4-T33] R-3: StoreReader.invalidate drops the matching roadmap entries', async () => {
      const src = answeringSource()
      const store = new StoreReader({ getCfabDir: async () => '/tmp/s1', roadmapViewSource: src.source })
      await store.getRoadmap('e', 's')
      store.invalidate('planning/e')
      await store.getRoadmap('e', 's')
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-T34] R-3: handleStoreReloaded drops roadmap entries before its first await', async () => {
      const dir = await tempStore()
      const src = answeringSource()
      const store = new StoreReader({ getCfabDir: async () => dir, roadmapViewSource: src.source })
      await store.getRoadmaps()
      const reloaded = store.handleStoreReloaded()
      await store.getRoadmaps()
      await reloaded
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-X1] R-3: StoreReader.invalidateAll drops every roadmap entry', async () => {
      const src = answeringSource()
      const store = new StoreReader({ getCfabDir: async () => '/tmp/s1', roadmapViewSource: src.source })
      await store.getRoadmapLog('e', 's')
      store.invalidateAll()
      await store.getRoadmapLog('e', 's')
      assert.equal(src.calls.length, 2)
    }],
    ['[R4-X2] R-3: an error result reaches its callers but is not stored, so the next read spawns again', async () => {
      const src = answeringSource(() => failure('SPAWN_TIMEOUT', undefined, 'timed out', 'show roadmap-log'))
      const r = reader(src.source, '/tmp/s1')
      assert.deepEqual(await r.getRoadmapLog('e', 's'), { state: 'error', message: 'timed out' })
      await r.getRoadmapLog('e', 's')
      assert.equal(src.calls.length, 2)
    }]
  ]
}

function step5Checks(): Definition[] {
  return [
    ['[R5-T1] R-8: a roadmap.json path resolves to a roadmap ref', () => {
      assert.deepEqual(resolveEntityRef('planning/epics/e/roadmaps/s/roadmap.json'), { entityType: 'roadmap', ref: { epic: 'e', roadmap: 's' } })
    }],
    ['[R5-T2] R-8: a roadmap document path resolves to a roadmap ref with its doc', () => {
      assert.deepEqual(resolveEntityRef('planning/epics/e/roadmaps/s/docs/backlog.md'),
        { entityType: 'roadmap', ref: { epic: 'e', roadmap: 's', doc: 'backlog' } })
    }],
    ['[R5-T3] R-8: a document name that fails its rule resolves to null', () => {
      assert.equal(resolveEntityRef('planning/epics/e/roadmaps/s/docs/Bad Name.md'), null)
    }],
    ['[R5-T4] R-8: any other file under a roadmap folder resolves to null', () => {
      assert.equal(resolveEntityRef('planning/epics/e/roadmaps/s/other.txt'), null)
      assert.equal(resolveEntityRef('planning/epics/e/roadmaps/s/log.json'), null)
    }],
    ['[R5-T5] R-8: existing planning paths still resolve as before', () => {
      assert.deepEqual(resolveEntityRef('planning/epics/e/features/f/frd.md'), { entityType: 'feature', ref: { epic: 'e', feature: 'f' } })
    }],
    ['[R5-T6] R-8: roadmapDocPath builds the store path of a document', () => {
      assert.equal(roadmapDocPath('e', 's', 'backlog'), 'planning/epics/e/roadmaps/s/docs/backlog.md')
    }],
    ['[R5-T7] R-8: roadmapDocPath returns null when any part fails its rule', () => {
      for (const [e, slug, name] of [['e', 's', '../x'], ['e', 's', 'Backlog'], ['e', 's/x', 'backlog'], ['-x', 's', 'backlog']]) {
        assert.equal(roadmapDocPath(e, slug, name), null, `${e} ${slug} ${name}`)
      }
    }]
  ]
}

function prefixKeys(invalidations: Invalidation[]): string[] {
  return invalidations.flatMap((entry) => (entry.kind === 'prefix' ? [JSON.stringify(entry.queryKey)] : []))
}

function predicates(invalidations: Invalidation[]): ((key: readonly unknown[]) => boolean)[] {
  return invalidations.flatMap((entry) => (entry.kind === 'predicate' ? [entry.matches] : []))
}

function step6Checks(): Definition[] {
  const roadmapTopics = ['planning/e/roadmaps/s/*', 'planning/e', 'planning/*']
  const roadmapRef = { kind: 'roadmap', id: 's', parents: ['e'] }
  const classifiesAsRoadmap = (path: string): void => {
    const event = classifyPath(path)
    assert.deepEqual(event?.topics, roadmapTopics)
    assert.deepEqual(event?.entityRef, roadmapRef)
  }
  return [
    ['[R6-T1] R-6: a roadmap.json write gives the roadmap topic, the epic topic and planning/*', () => {
      classifiesAsRoadmap('planning/epics/e/roadmaps/s/roadmap.json')
    }],
    ['[R6-T2] R-6: a log.json write classifies the same way', () => {
      classifiesAsRoadmap('planning/epics/e/roadmaps/s/log.json')
    }],
    ['[R6-T3] R-6: a document write classifies to the roadmap topic', () => {
      classifiesAsRoadmap('planning/epics/e/roadmaps/s/docs/backlog.md')
    }],
    ['[R6-T4] R-6: an engine temporary file inside a roadmap folder classifies to the roadmap topic', () => {
      classifiesAsRoadmap('planning/epics/e/roadmaps/s/roadmap.json.tmp')
    }],
    ['[R6-T5] R-6: a file directly under roadmaps/ keeps the epic fall-through', () => {
      const event = classifyPath('planning/epics/e/roadmaps/stray.json')
      assert.deepEqual(event?.topics, ['planning/e', 'planning/*'])
      assert.deepEqual([event?.entityRef?.kind, event?.entityRef?.id], ['epic', 'e'])
    }],
    ['[R6-T6] R-6: the roadmap folder path itself keeps the epic fall-through', () => {
      const event = classifyPath('planning/epics/e/roadmaps/s')
      assert.deepEqual(event?.topics, ['planning/e', 'planning/*'])
      assert.ok(!event?.topics.some((topic) => topic.startsWith('planning/e/roadmaps/')))
    }],
    ['[R6-T7] R-6: feature paths classify as before', () => {
      const event = classifyPath('planning/epics/e/features/f/feature.json')
      assert.deepEqual(event?.topics, ['planning/e/features/f/*', 'planning/e', 'planning/*'])
      assert.equal(event?.entityRef?.kind, 'feature')
    }],
    ['[R6-T8] R-6: planning/* invalidates the roadmap list and still the epic list', () => {
      const keys = prefixKeys(queryKeysForTopic('planning/*'))
      assert.ok(keys.includes('["roadmaps"]'), JSON.stringify(keys))
      assert.ok(keys.includes('["epics"]'), JSON.stringify(keys))
    }],
    ['[R6-T9] R-6: an epic topic invalidates that epic\'s roadmaps and its features\' roadmap items', () => {
      const invalidations = queryKeysForTopic('planning/e')
      assert.ok(prefixKeys(invalidations).includes('["roadmap","e"]'), JSON.stringify(prefixKeys(invalidations)))
      assert.ok(predicates(invalidations).some((matches) => matches(['feature', 'e', 'f', 'roadmap-items'])))
    }],
    ['[R6-T10] R-6: the epic topic\'s predicate leaves other feature keys alone', () => {
      const matchers = predicates(queryKeysForTopic('planning/e'))
      assert.ok(matchers.length > 0)
      for (const matches of matchers) {
        assert.equal(matches(['feature', 'e', 'f']), false)
        assert.equal(matches(['feature', 'x', 'f', 'roadmap-items']), false)
      }
    }],
    ['[R6-T11] R-6: a roadmap folder topic invalidates exactly that roadmap\'s log and documents', () => {
      assert.deepEqual(queryKeysForTopic('planning/e/roadmaps/s/*'), [
        { kind: 'prefix', queryKey: ['roadmap', 'e', 's', 'log'] },
        { kind: 'prefix', queryKey: ['roadmap-doc', 'e', 's'] }
      ])
    }],
    ['[R6-T12] R-6: a roadmap event reads as "roadmap e/s updated" in the activity feed', () => {
      const event = (count: number): TopicEvent => ({ topic: 'planning/e/roadmaps/s/*', entityRef: { kind: 'roadmap', id: 's', parents: ['e'] }, count, reread: false } as TopicEvent)
      assert.equal(toActivityEntry(event(1)).classification, 'roadmap e/s updated')
      assert.equal(toActivityEntry(event(3)).classification, 'roadmap e/s updated (3 changes)')
    }],
    ['a broader topic counts every change and only those of its own as its own', () => {
      const emitted: CoalescedEmission[] = []
      const coalescer = new Coalescer((emission) => emitted.push(emission))
      for (const path of ['features/f/frd.md', 'features/f/feature.json', 'epic.json']) {
        const { topics } = classifyPath(`planning/epics/e/${path}`) ?? { topics: [] }
        for (const topic of topics) coalescer.record(topic, topic === topics[0])
      }
      coalescer.flushAll()
      assert.deepEqual(emitted.map(({ topic, count, own }) => [topic, count, own]), [['planning/e/features/f/*', 2, 2], ['planning/e', 3, 1], ['planning/*', 3, 0]])
    }],
    ['a change of an epic is one entry, and the index that follows it is none', () => {
      const epic: EntityRef = { kind: 'epic', id: 'e' }
      const event = (topic: TopicEvent['topic'], count: number, entityRef?: EntityRef): TopicEvent => ({ topic, count, reread: false, entityRef })
      const words = (of: TopicEvent, own: { count: number; entityRef?: EntityRef }): string | undefined => ownActivityEntry(of, own)?.classification
      assert.equal(words(event('planning/e', 7, epic), { count: 7, entityRef: epic }), 'epic e updated (7 changes)')
      assert.equal(words(event('planning/*', 10, epic), { count: 3 }), undefined)
      assert.equal(words(event('planning/*', 3), { count: 3 }), 'planning updated (3 changes)')
      assert.equal(words(event('planning/e', 5, { kind: 'feature', id: 'f', parents: ['e'] }), { count: 1, entityRef: epic }), 'epic e updated')
    }]
  ]
}

function step7Checks(): Definition[] {
  const attach = (type: string, ref: string): SessionAttachment => ({ type, ref } as SessionAttachment)
  const id32 = `A${'b'.repeat(31)}`
  const id33 = `A${'b'.repeat(32)}`
  return [
    ['[R7-T1] R-9: deriveEpicSlug takes the epic from a roadmap attachment', () => {
      assert.equal(deriveEpicSlug(attach('roadmap', 'e/s')), 'e')
    }],
    ['[R7-T2] R-9: deriveEpicSlug keeps its answers for the existing types', () => {
      assert.deepEqual(
        [deriveEpicSlug(attach('feature', 'e/f')), deriveEpicSlug(attach('epic', 'e')), deriveEpicSlug(attach('project', 'cfab')), deriveEpicSlug(undefined)],
        ['e', 'e', null, null]
      )
    }],
    ['[R7-T3] R-9: matchesAttachment matches a roadmap watcher ref to its attachment', () => {
      assert.equal(matchesAttachment(attach('roadmap', 'e/s'), { kind: 'roadmap', id: 's', parents: ['e'] }), true)
    }],
    ['[R7-T4] R-9: matchesAttachment refuses another kind or another roadmap', () => {
      assert.equal(matchesAttachment(attach('roadmap', 'e/s'), { kind: 'feature', id: 's', parents: ['e'] }), false)
      assert.equal(matchesAttachment(attach('roadmap', 'e/s'), { kind: 'roadmap', id: 't', parents: ['e'] }), false)
    }],
    ['[R7-T5] R-9: the notification mapper gives a roadmap ref for a roadmap attachment', () => {
      assert.deepEqual(attachmentToEntityRef(attach('roadmap', 'e/s')), { entityType: 'roadmap', ref: { epic: 'e', roadmap: 's' } })
    }],
    ['[R7-T6] R-9: the notification mapper never turns a roadmap into a feature ref', () => {
      const answers = [attachmentToEntityRef(attach('roadmap', 'e/s')), attachmentToEntityRef(attach('roadmap', 'e'))]
      assert.ok(answers.every((answer) => answer?.entityType !== 'feature'))
      assert.equal(answers[1], undefined)
    }],
    ['[R7-T7] R-9: the notification mapper keeps its answers for the existing types', () => {
      assert.deepEqual(
        [attachmentToEntityRef(attach('feature', 'e/f')), attachmentToEntityRef(attach('quest', 'e/q')), attachmentToEntityRef(attach('epic', 'e'))],
        [{ entityType: 'feature', ref: { epic: 'e', feature: 'f' } }, { entityType: 'quest', ref: { epic: 'e', quest: 'q' } }, { entityType: 'epic', ref: { epic: 'e' } }]
      )
    }],
    ['[R7-T8] R-10: continue stages the planner on the roadmap', () => {
      assert.deepEqual(roadmapLaunch({ kind: 'continue', epic: 'checkout-v2', slug: 'release-2' }), {
        agentType: 'planner',
        attachment: { type: 'roadmap', ref: 'checkout-v2/release-2' },
        intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ' roadmap checkout-v2/release-2' }
      })
    }],
    ['[R7-T9] R-10: discuss stages the ask', () => {
      const launch = roadmapLaunch({ kind: 'discuss', epic: 'checkout-v2', slug: 'release-2', ask: 'Q-1' })
      assert.equal(launch?.intent.kind === 'workflow' ? launch.intent.taskSuffix : null, ' roadmap checkout-v2/release-2 discuss Q-1')
      assert.deepEqual([launch?.attachment, launch?.agentType], [{ type: 'roadmap', ref: 'checkout-v2/release-2' }, 'planner'])
    }],
    ['[R7-T10] R-10: create stages the stub', () => {
      const launch = roadmapLaunch({ kind: 'create', epic: 'checkout-v2', slug: 'release-2', item: 'C3' })
      assert.equal(launch?.intent.kind === 'workflow' ? launch.intent.taskSuffix : null, ' roadmap checkout-v2/release-2 create C3')
      assert.deepEqual([launch?.attachment, launch?.agentType], [{ type: 'roadmap', ref: 'checkout-v2/release-2' }, 'planner'])
    }],
    ['[R7-T11] R-10: start attaches to the epic', () => {
      assert.deepEqual(roadmapLaunch({ kind: 'start', epic: 'loyalty-program' }), {
        agentType: 'planner',
        attachment: { type: 'epic', ref: 'loyalty-program' },
        intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ' roadmap new loyalty-program' }
      })
    }],
    ['[R7-T12] R-10: bad ask and item ids give null', () => {
      for (const id of ['a b', '..', 'x..y', '-x', 'x/y', id33]) {
        assert.equal(roadmapLaunch({ kind: 'discuss', epic: 'checkout-v2', slug: 'release-2', ask: id }), null, id)
        assert.equal(roadmapLaunch({ kind: 'create', epic: 'checkout-v2', slug: 'release-2', item: id }), null, id)
      }
    }],
    ['[R7-T13] R-10: a 32-character id is accepted', () => {
      const launch = roadmapLaunch({ kind: 'create', epic: 'checkout-v2', slug: 'release-2', item: id32 })
      assert.ok(launch)
      assert.ok(launch.intent.kind === 'workflow' && launch.intent.taskSuffix.endsWith(` create ${id32}`))
    }],
    ['[R7-T14] R-10: a bad epic or slug gives null for every action', () => {
      assert.equal(roadmapLaunch({ kind: 'continue', epic: '-x', slug: 'release-2' }), null)
      assert.equal(roadmapLaunch({ kind: 'continue', epic: 'checkout-v2', slug: 'Release-2' }), null)
      assert.equal(roadmapLaunch({ kind: 'start', epic: '..' }), null)
    }],
    ['[R7-X1] R-9: entityRefPath joins parents and id, and a missing attachment maps to nothing', () => {
      assert.equal(entityRefPath({ kind: 'roadmap', id: 's', parents: ['e'] }), 'e/s')
      assert.equal(entityRefPath({ kind: 'epic', id: 'e' }), 'e')
      assert.equal(attachmentToEntityRef(undefined), undefined)
      assert.equal(matchesAttachment(undefined, { kind: 'roadmap', id: 's', parents: ['e'] }), false)
    }]
  ]
}

function step8Checks(): Definition[] {
  return [
    ['[R8-T1] R-17: each known status maps to its label and token pair', () => {
      const expected: [string, string, string][] = [
        ['landed', 'Landed', 'status-executed'], ['ready_to_run', 'Ready to run', 'status-active'],
        ['in_planning', 'In planning', 'status-milestone'], ['startable', 'Startable', 'status-dev-frd'],
        ['waiting', 'Waiting', 'status-waiting'], ['idea', 'Idea', 'status-neutral']
      ]
      for (const [status, label, token] of expected) {
        assert.deepEqual(roadmapStatusStyle(status), { label, token, dimmed: false }, status)
      }
    }],
    ['[R8-T2] R-17: parked is neutral and dimmed', () => {
      assert.deepEqual(roadmapStatusStyle('parked'), { label: 'Parked', token: 'status-neutral', dimmed: true })
    }],
    ['[R8-T3] R-2: an unknown status is neutral with its raw text as the label', () => {
      assert.deepEqual(roadmapStatusStyle('blocked'), { label: 'blocked', token: 'status-neutral', dimmed: false })
    }],
    ['[R8-T4] R-17: only parked is dimmed', () => {
      for (const status of [...ROADMAP_STATUSES, 'blocked', '']) {
        assert.equal(roadmapStatusStyle(status).dimmed, status === 'parked', status)
      }
    }],
    ['[R8-T5] R-17: ROADMAP_STATUSES lists the seven names in bar order', () => {
      assert.deepEqual([...ROADMAP_STATUSES], ['landed', 'ready_to_run', 'in_planning', 'startable', 'waiting', 'idea', 'parked'])
    }],
    ['[R8-T6] R-17: the column labels read Landed, Now, Next, After and Later', () => {
      assert.deepEqual(['landed', 'now', 'next', 'after', 'later'].map(columnLabel), ['Landed', 'Now', 'Next', 'After', 'Later'])
    }]
  ]
}

function summaryEntry(epic: string, slug: string, status: string, openAsks = 0, lastActivity = '2026-08-08T10:00:00Z'): RoadmapListEntry {
  const entry = asRoadmapList([listEntry({ epic, slug, status, last_activity_at: lastActivity })])?.[0]
  assert.ok(entry && entry.valid)
  entry.counts.open_asks = openAsks
  return entry
}

function invalidEntry(epic: string, slug: string): RoadmapListEntry {
  return { epic, slug, valid: false, problems: [{ path: 'roadmap.json', reason: 'unreadable', message: 'not JSON' }] }
}

function step9Checks(): Definition[] {
  return [
    ['[R9-T1] R-12: one active roadmap with two open asks is summarized with its slug', () => {
      const map = summarizeRoadmapsByEpic([summaryEntry('checkout-v2', 'release-2', 'active', 2)])
      assert.deepEqual(map.get('checkout-v2'), { active: 1, openAsks: 2, invalid: false, singleSlug: 'release-2' })
    }],
    ['[R9-T2] R-12: an archived roadmap is left out of the summary', () => {
      const map = summarizeRoadmapsByEpic([summaryEntry('checkout-v2', 'release-2', 'active', 2), summaryEntry('checkout-v2', 'ops-backlog', 'archived', 4)])
      assert.deepEqual(map.get('checkout-v2'), { active: 1, openAsks: 2, invalid: false, singleSlug: 'release-2' })
    }],
    ['[R9-T3] R-12: two active roadmaps give no single slug and the sum of their asks', () => {
      const map = summarizeRoadmapsByEpic([summaryEntry('checkout-v2', 'release-2', 'active', 2), summaryEntry('checkout-v2', 'release-3', 'active', 1)])
      assert.deepEqual(map.get('checkout-v2'), { active: 2, openAsks: 3, invalid: false, singleSlug: null })
    }],
    ['[R9-T4] R-12: an epic whose only entry is invalid counts it as active', () => {
      const map = summarizeRoadmapsByEpic([invalidEntry('checkout-v2', 'legacy-plan')])
      assert.deepEqual(map.get('checkout-v2'), { active: 1, openAsks: 0, invalid: true, singleSlug: 'legacy-plan' })
    }],
    ['[R9-T5] R-12: an epic with only archived roadmaps is absent, and an empty list gives an empty map', () => {
      assert.equal(summarizeRoadmapsByEpic([summaryEntry('checkout-v2', 'ops-backlog', 'archived')]).has('checkout-v2'), false)
      assert.equal(summarizeRoadmapsByEpic([]).size, 0)
    }],
    ['[R9-T6] R-11: the strip puts active valid roadmaps first, newest activity first, then invalid ones by slug', () => {
      const entries = [
        summaryEntry('checkout-v2', 'alpha', 'active', 0, '2026-08-01T00:00:00Z'),
        summaryEntry('checkout-v2', 'beta', 'active', 0, '2026-08-08T10:00:00Z'),
        invalidEntry('checkout-v2', 'zeta'),
        invalidEntry('checkout-v2', 'gamma')
      ]
      const strip = stripEntries(entries, 'checkout-v2')
      assert.deepEqual(strip.cards.map((entry) => entry.slug), ['beta', 'alpha', 'gamma', 'zeta'])
      assert.deepEqual(strip.archived, [])
    }],
    ['[R9-T7] R-11: the strip sets archived roadmaps apart', () => {
      const strip = stripEntries([summaryEntry('checkout-v2', 'release-2', 'active'), summaryEntry('checkout-v2', 'ops-backlog', 'archived')], 'checkout-v2')
      assert.deepEqual(strip.cards.map((entry) => entry.slug), ['release-2'])
      assert.deepEqual(strip.archived.map((entry) => entry.slug), ['ops-backlog'])
    }],
    ['[R9-T8] R-11: the strip leaves out other epics\' roadmaps', () => {
      const strip = stripEntries([summaryEntry('checkout-v2', 'release-2', 'active'), summaryEntry('loyalty-program', 'points-2', 'active')], 'loyalty-program')
      assert.deepEqual(strip.cards.map((entry) => entry.slug), ['points-2'])
      assert.ok([...strip.cards, ...strip.archived].every((entry) => entry.epic !== 'checkout-v2'))
    }],
    ['[R9-X1] R-11: the delete-epic note names the roadmaps only when there are some', () => {
      assert.deepEqual([0, 1, 3].map(roadmapDeleteNote), ['', 'Its 1 roadmap is deleted with it.', 'Its 3 roadmaps are deleted with it.'])
    }]
  ]
}

function chipItem(overrides: Partial<FeatureRoadmapItem>): FeatureRoadmapItem {
  return {
    roadmap: 'release-2', roadmap_name: 'Release 2', item: 'C2', title: 'Promotions', lane: 'cart',
    lane_name: 'Cart', horizon: 'now', status: 'ready_to_run', column: 'now', ...overrides
  }
}

function step10Checks(): Definition[] {
  const slugsOf = (map: Map<string, RoadmapListEntry[]>, epic: string): string[] | undefined => map.get(epic)?.map((entry) => entry.slug)
  return [
    ['[R10-T1] R-13: roadmapsByEpic groups entries by epic in slug order', () => {
      const map = roadmapsByEpic([
        summaryEntry('checkout-v2', 'release-2', 'active'), summaryEntry('loyalty-program', 'points-2', 'active'),
        summaryEntry('checkout-v2', 'ops-backlog', 'archived')
      ])
      assert.deepEqual(slugsOf(map, 'checkout-v2'), ['ops-backlog', 'release-2'])
      assert.deepEqual(slugsOf(map, 'loyalty-program'), ['points-2'])
    }],
    ['[R10-T2] R-13: roadmapsByEpic keeps invalid and archived entries', () => {
      const map = roadmapsByEpic([
        summaryEntry('checkout-v2', 'release-2', 'active'), summaryEntry('checkout-v2', 'ops-backlog', 'archived'), invalidEntry('checkout-v2', 'legacy-plan')
      ])
      assert.deepEqual(slugsOf(map, 'checkout-v2'), ['legacy-plan', 'ops-backlog', 'release-2'])
    }],
    ['[R10-T3] R-13: roadmapsByEpic gives an empty map for an empty list', () => {
      assert.equal(roadmapsByEpic([]).size, 0)
    }],
    ['[R10-T4] R-14: the chip label names the item, its column label and the roadmap name', () => {
      assert.equal(chipLabel(chipItem({})), 'On roadmap: C2 · Now · Release 2')
    }],
    ['[R10-T5] R-14: a landed column reads "Landed"', () => {
      assert.equal(chipLabel(chipItem({ item: 'C1', horizon: 'now', column: 'landed' })), 'On roadmap: C1 · Landed · Release 2')
    }],
    ['[R10-T6] R-14: a null column falls back to the horizon\'s label', () => {
      assert.equal(chipLabel(chipItem({ item: 'C9', horizon: 'next', column: null })), 'On roadmap: C9 · Next · Release 2')
    }],
    ['[R10-T7] R-14: the horizon is never used when the column is set', () => {
      assert.ok(!chipLabel(chipItem({ item: 'C1', horizon: 'now', column: 'landed' })).includes('Now'))
    }]
  ]
}

/** release2View() narrowed, as the graph receives it. */
function release2(mutate?: (data: Rec) => void): RoadmapView {
  const data = release2View()
  mutate?.(data)
  const narrowed = asRoadmapView(data)
  assert.ok(narrowed)
  return narrowed
}

const SHOWN = { hiddenLanes: [] as string[], landedCollapsed: false }

function laneOf(layout: RoadmapLayout, id: string): RoadmapLayout['lanes'][number] {
  const lane = layout.lanes.find((entry) => entry.id === id)
  assert.ok(lane, `lane ${id}`)
  return lane
}

function nodeOf(layout: RoadmapLayout, id: string): RoadmapLayout['nodes'][number] {
  const node = layout.nodes.find((entry) => entry.id === id)
  assert.ok(node, `node ${id}`)
  return node
}

function step11Checks(): Definition[] {
  return [
    ['[R11-T1] R-16: lanes follow their index order and columns sit at the column pitch', () => {
      const layout = layoutRoadmap(release2(), SHOWN)
      assert.deepEqual(layout.lanes.map((lane) => lane.id), ['cart', 'payments', 'ops'])
      assert.deepEqual(layout.columns.map((column) => [column.id, column.x, column.width, column.collapsed]), [
        ['landed', 208, 212, false], ['now', 460, 212, false], ['next', 712, 212, false], ['after', 964, 212, false], ['later', 1216, 212, false]
      ])
    }],
    ['[R11-T2] R-16: a node sits at its column\'s x and its lane\'s band plus its cell offset', () => {
      const layout = layoutRoadmap(release2(), SHOWN)
      const cart = laneOf(layout, 'cart')
      assert.deepEqual(nodeOf(layout, 'C2'), { id: 'C2', x: 460, y: cart.y + 28, width: 212, height: 64, lane: 'cart', column: 'now' })
      assert.deepEqual([nodeOf(layout, 'C3').x, nodeOf(layout, 'C3').y], [460, cart.y + 28 + 80])
    }],
    ['[R11-T3] R-16: the tied cell places O3 one row below O2', () => {
      const layout = layoutRoadmap(release2(), SHOWN)
      assert.deepEqual([nodeOf(layout, 'O2').x, nodeOf(layout, 'O3').x], [1216, 1216])
      assert.equal(nodeOf(layout, 'O3').y - nodeOf(layout, 'O2').y, 80)
    }],
    ['[R11-T4] R-16: lane heights follow their row count', () => {
      const layout = layoutRoadmap(release2(), SHOWN)
      assert.deepEqual(['cart', 'payments', 'ops'].map((id) => laneOf(layout, id).height), [188, 108, 188])
    }],
    ['[R11-T5] R-16: a lane with no items keeps one row', () => {
      const layout = layoutRoadmap(release2((data) => {
        (data.lanes as Rec[]).push({ id: 'qa', name: 'QA', subtitle: null, index: 3 })
      }), SHOWN)
      assert.equal(laneOf(layout, 'qa').height, 108)
      assert.ok(!layout.nodes.some((node) => node.lane === 'qa'))
    }],
    ['[R11-T6] R-16: hiding a lane removes its nodes and moves the next lane up by its height', () => {
      const view = release2()
      const before = laneOf(layoutRoadmap(view, SHOWN), 'ops').y
      const layout = layoutRoadmap(view, { hiddenLanes: ['payments'], landedCollapsed: false })
      assert.ok(!layout.nodes.some((node) => ['P1', 'P2', 'P3'].includes(node.id)))
      assert.deepEqual(layout.lanes.map((lane) => lane.id), ['cart', 'ops'])
      assert.equal(laneOf(layout, 'ops').y, before - 108)
    }],
    ['[R11-T7] R-16: collapsed Landed narrows column 0 and counts each lane\'s landed items', () => {
      const layout = layoutRoadmap(release2(), { hiddenLanes: [], landedCollapsed: true })
      assert.deepEqual([layout.columns[0].id, layout.columns[0].width, layout.columns[0].collapsed], ['landed', 64, true])
      assert.equal(layout.columns[1].x, layout.columns[0].x + 64 + 40)
      assert.ok(!layout.nodes.some((node) => ['C1', 'P1', 'O0'].includes(node.id)))
      assert.deepEqual(layout.lanes.map((lane) => lane.landedCount), [1, 1, 1])
    }],
    ['[R11-T8] R-16: the width depends only on the columns and the Landed state', () => {
      const full = release2()
      const fewer = release2((data) => { data.items = (data.items as Rec[]).filter((item) => !['C3', 'C4', 'O3'].includes(item.id as string)) })
      assert.deepEqual([layoutRoadmap(full, SHOWN).width, layoutRoadmap(fewer, SHOWN).width], [1468, 1468])
      const collapsed = { hiddenLanes: [] as string[], landedCollapsed: true }
      assert.deepEqual([layoutRoadmap(full, collapsed).width, layoutRoadmap(fewer, collapsed).width], [1320, 1320])
    }],
    ['[R11-T9] R-16: the reading order goes lane by lane, then column, then cell', () => {
      assert.deepEqual(layoutRoadmap(release2(), SHOWN).order, ['C1', 'C2', 'C3', 'C4', 'P1', 'P2', 'P3', 'O0', 'O1', 'O2', 'O3'])
    }],
    ['[R11-T10] R-2: an item whose column is not in the view\'s columns gets no node', () => {
      const base = layoutRoadmap(release2(), SHOWN)
      const layout = layoutRoadmap(release2((data) => {
        (data.items as Rec[]).push({ ...(data.items as Rec[])[0], id: 'Z1', lane: 'cart', column: 'someday', cell_index: 0 })
      }), SHOWN)
      assert.ok(!layout.nodes.some((node) => node.id === 'Z1'))
      assert.ok(!layout.order.includes('Z1'))
      assert.deepEqual(layout.nodes, base.nodes)
    }],
    ['[R11-T11] R-16: a hidden lane name that matches no lane changes nothing', () => {
      const view = release2()
      assert.deepEqual(layoutRoadmap(view, { hiddenLanes: ['nowhere'], landedCollapsed: false }), layoutRoadmap(view, SHOWN))
    }],
    ['[R11-T12] R-16: two calls with equal input are deep-equal', () => {
      const state = { hiddenLanes: ['ops'], landedCollapsed: true }
      assert.deepEqual(layoutRoadmap(release2(), state), layoutRoadmap(release2(), { ...state, hiddenLanes: [...state.hiddenLanes] }))
    }],
    ['[R11-T13] R-16: the layout does not change the view', () => {
      const view = release2()
      const before = clone(view)
      layoutRoadmap(view, { hiddenLanes: ['payments'], landedCollapsed: true })
      assert.deepEqual(view, before)
    }]
  ]
}

type Point = [number, number]

function segmentsOf(route: RoutedEdge): [Point, Point][] {
  return route.points.slice(1).map((point, index) => [route.points[index], point])
}

/** The part of an axis-aligned segment inside a closed box, as [from, to] along the segment, or null. */
function boxContact([a, b]: [Point, Point], node: RoadmapLayout['nodes'][number]): [Point, Point] | null {
  const [left, right, top, bottom] = [node.x, node.x + node.width, node.y, node.y + node.height]
  if (a[1] === b[1]) {
    const y = a[1]
    const lo = Math.max(Math.min(a[0], b[0]), left)
    const hi = Math.min(Math.max(a[0], b[0]), right)
    return y >= top && y <= bottom && lo <= hi ? [[lo, y], [hi, y]] : null
  }
  const x = a[0]
  const lo = Math.max(Math.min(a[1], b[1]), top)
  const hi = Math.min(Math.max(a[1], b[1]), bottom)
  return x >= left && x <= right && lo <= hi ? [[x, lo], [x, hi]] : null
}

function routesOf(view: RoadmapView, state = SHOWN): { layout: RoadmapLayout; routes: RoutedEdge[] } {
  const layout = layoutRoadmap(view, state)
  return { layout, routes: routeEdges(view, layout) }
}

function routeOf(routes: RoutedEdge[], from: string, to: string): RoutedEdge {
  const route = routes.find((entry) => entry.from === from && entry.to === to)
  assert.ok(route, `route ${from} -> ${to}`)
  return route
}

function horizontalYs(route: RoutedEdge): number[] {
  return segmentsOf(route).filter(([a, b]) => a[1] === b[1]).map(([a]) => a[1])
}

function inBand(y: number, lane: RoadmapLayout['lanes'][number]): boolean {
  return y >= lane.bandY && y < lane.bandY + 28
}

function step12Checks(): Definition[] {
  const pairs = (routes: RoutedEdge[]): string[] => routes.map((route) => `${route.from}>${route.to}`)
  return [
    ['[R12-T1] R-18: one route per dependency, in stored item order, from dependency to dependent', () => {
      const { routes } = routesOf(release2())
      assert.deepEqual(routes.map((route) => [route.from, route.to, route.soft]), [
        ['C1', 'C2', false], ['P2', 'C3', true], ['C2', 'C4', false], ['C1', 'P2', false], ['O2', 'O1', false], ['O2', 'O3', false]
      ])
    }],
    ['[R12-T2] R-18: every segment is horizontal or vertical', () => {
      const { routes } = routesOf(release2())
      for (const route of routes) {
        for (const [a, b] of segmentsOf(route)) assert.ok(a[0] === b[0] || a[1] === b[1], `${route.from}>${route.to} ${JSON.stringify([a, b])}`)
      }
    }],
    ['[R12-T3] R-18: each route starts on its source\'s right edge and ends on its target\'s left edge', () => {
      const { layout, routes } = routesOf(release2())
      for (const route of routes) {
        const source = nodeOf(layout, route.from)
        const target = nodeOf(layout, route.to)
        const [fx, fy] = route.points[0]
        const [lx, ly] = route.points[route.points.length - 1]
        assert.equal(fx, source.x + 212)
        assert.ok(fy >= source.y && fy <= source.y + 64, `${route.from} exit ${fy}`)
        assert.equal(lx, target.x)
        assert.ok(ly >= target.y && ly <= target.y + 64, `${route.to} entry ${ly}`)
      }
    }],
    ['[R12-T4] R-18: no segment crosses a node box', () => {
      const { layout, routes } = routesOf(release2())
      for (const route of routes) {
        const segments = segmentsOf(route)
        segments.forEach((segment, index) => {
          for (const node of layout.nodes) {
            const contact = boxContact(segment, node)
            if (!contact) continue
            const single = contact[0][0] === contact[1][0] && contact[0][1] === contact[1][1]
            const first = index === 0 && node.id === route.from && single && contact[0][0] === route.points[0][0] && contact[0][1] === route.points[0][1]
            const lastPoint = route.points[route.points.length - 1]
            const last = index === segments.length - 1 && node.id === route.to && single && contact[0][0] === lastPoint[0] && contact[0][1] === lastPoint[1]
            assert.ok(first || last, `${route.from}>${route.to} segment ${index} meets ${node.id} at ${JSON.stringify(contact)}`)
          }
        })
      }
    }],
    ['[R12-T5] R-18: a next-column edge between nodes at one height is one straight segment', () => {
      const route = routeOf(routesOf(release2()).routes, 'C2', 'C4')
      assert.equal(route.points.length, 2)
      assert.equal(route.points[0][1], route.points[1][1])
    }],
    ['[R12-T6] R-18: a next-column edge from a node with two exits has three segments', () => {
      assert.equal(routeOf(routesOf(release2()).routes, 'C1', 'C2').points.length, 4)
    }],
    ['[R12-T7] R-18: a column-skipping cross-lane edge runs along the target lane\'s band', () => {
      const { layout, routes } = routesOf(release2())
      const payments = laneOf(layout, 'payments')
      assert.ok(horizontalYs(routeOf(routes, 'C1', 'P2')).some((y) => inBand(y, payments)))
    }],
    ['[R12-T8] R-18: a same-column edge runs along the target lane\'s band', () => {
      const { layout, routes } = routesOf(release2())
      const route = routeOf(routes, 'O2', 'O3')
      assert.ok(horizontalYs(route).some((y) => inBand(y, laneOf(layout, 'ops'))))
      const o3 = nodeOf(layout, 'O3')
      const last = route.points[route.points.length - 1]
      assert.ok(last[0] === o3.x && last[1] >= o3.y && last[1] <= o3.y + 64)
    }],
    ['[R12-T9] R-18: a backward edge runs along the target lane\'s band', () => {
      const { layout, routes } = routesOf(release2())
      const route = routeOf(routes, 'O2', 'O1')
      assert.ok(horizontalYs(route).some((y) => inBand(y, laneOf(layout, 'ops'))))
      const o1 = nodeOf(layout, 'O1')
      const last = route.points[route.points.length - 1]
      assert.ok(last[0] === o1.x && last[1] >= o1.y && last[1] <= o1.y + 64)
    }],
    ['[R12-T10] R-18: edges whose vertical segments share a gap get different channels', () => {
      const { layout, routes } = routesOf(release2())
      const gap = layout.gaps.find((entry) => entry.index === 0)
      assert.ok(gap)
      const channelIn = (route: RoutedEdge): number => {
        const vertical = segmentsOf(route).find(([a, b]) => a[0] === b[0] && a[0] > gap.x && a[0] < gap.x + gap.width)
        assert.ok(vertical, `${route.from}>${route.to} has no vertical in the landed gap`)
        return vertical[0][0]
      }
      const a = channelIn(routeOf(routes, 'C1', 'C2'))
      const b = channelIn(routeOf(routes, 'C1', 'P2'))
      assert.notEqual(a, b)
      for (const x of [a, b]) assert.ok([0, 1, 2, 3, 4].some((k) => x === gap.x + 8 + k * 6), String(x))
    }],
    ['[R12-T11] R-18: hiding payments leaves out both edges that touch it', () => {
      assert.deepEqual(pairs(routesOf(release2(), { hiddenLanes: ['payments'], landedCollapsed: false }).routes), ['C1>C2', 'C2>C4', 'O2>O1', 'O2>O3'])
    }],
    ['[R12-T12] R-18: collapsing Landed leaves out the edges from C1', () => {
      const { routes } = routesOf(release2(), { hiddenLanes: [], landedCollapsed: true })
      assert.deepEqual(routes.map((route) => [route.from, route.to, route.soft]), [
        ['P2', 'C3', true], ['C2', 'C4', false], ['O2', 'O1', false], ['O2', 'O3', false]
      ])
    }],
    ['[R12-T13] R-18: a dependency on an id with no item draws no edge and does not throw', () => {
      const view = release2((data) => {
        const c4 = (data.items as Rec[]).find((item) => item.id === 'C4') as Rec
        c4.depends_on = ['C2', 'ZZ']
      })
      const { routes } = routesOf(view)
      assert.ok(!routes.some((route) => route.from === 'ZZ'))
      routeOf(routes, 'C2', 'C4')
    }]
  ]
}

function cycleItems(hard: boolean): RoadmapView['items'] {
  const key = hard ? 'depends_on' : 'soft_depends_on'
  return release2((data) => {
    const base = (data.items as Rec[])[9]
    data.items = [{ ...base, id: 'X', [key]: ['Y'] }, { ...base, id: 'Y', [key]: ['X'] }]
  }).items
}

function step13Checks(): Definition[] {
  const sorted = (set: Set<string>): string[] => [...set].sort()
  return [
    ['[R13-T1] R-19: the trace of C2 is its chain and leaves out a sibling', () => {
      const trace = traceSet(release2().items, 'C2')
      assert.deepEqual(sorted(trace), ['C1', 'C2', 'C4'])
      assert.equal(trace.has('P2'), false)
    }],
    ['[R13-T2] R-19: the trace follows soft edges upstream', () => {
      assert.deepEqual(sorted(traceSet(release2().items, 'C3')), ['C1', 'C3', 'P2'])
    }],
    ['[R13-T3] R-19: the trace follows hard and soft edges downstream', () => {
      assert.deepEqual(sorted(traceSet(release2().items, 'C1')), ['C1', 'C2', 'C3', 'C4', 'P2'])
    }],
    ['[R13-T4] R-19: a node\'s siblings through a shared dependency are left out', () => {
      const trace = traceSet(release2().items, 'O1')
      assert.deepEqual(sorted(trace), ['O1', 'O2'])
      assert.equal(trace.has('O3'), false)
    }],
    ['[R13-T5] R-19: a soft cycle terminates', () => {
      assert.deepEqual(sorted(traceSet(cycleItems(false), 'X')), ['X', 'Y'])
    }],
    ['[R13-T6] R-19: a hard cycle terminates', () => {
      assert.deepEqual(sorted(traceSet(cycleItems(true), 'Y')), ['X', 'Y'])
    }],
    ['[R13-T7] R-19: dependentsOf lists hard and soft dependents in stored order', () => {
      const items = release2().items
      assert.deepEqual(['C1', 'O2', 'P2'].map((id) => dependentsOf(items, id).map((item) => item.id)), [['C2', 'P2'], ['O1', 'O3'], ['C3']])
    }],
    ['[R13-T8] R-19: dependentsOf gives [] for an item nothing depends on', () => {
      assert.deepEqual(dependentsOf(release2().items, 'C4'), [])
    }]
  ]
}

function askOf(id: string, status: string, openedAt: string): RoadmapAsk {
  return { id, title: id, detail: null, recommendation: null, items: [], status, answer: null, opened_at: openedAt, closed_at: null }
}

function fourAsks(): RoadmapAsk[] {
  return [
    askOf('Q-a', 'open', '2026-08-05T09:00:00Z'), askOf('Q-b', 'open', '2026-08-03T09:00:00Z'),
    askOf('Q-c', 'answered', '2026-08-01T09:00:00Z'), askOf('Q-d', 'withdrawn', '2026-07-30T09:00:00Z')
  ]
}

function step14Checks(): Definition[] {
  const ids = (asks: RoadmapAsk[]): string[] => asks.map((ask) => ask.id)
  return [
    ['[R14-T1] R-22: open asks come first, oldest first', () => {
      assert.deepEqual(ids(sortAsks(fourAsks()).open), ['Q-b', 'Q-a'])
    }],
    ['[R14-T2] R-22: answered and withdrawn asks go to the second group, oldest first', () => {
      const { open, closed } = sortAsks(fourAsks())
      assert.deepEqual(ids(closed), ['Q-d', 'Q-c'])
      assert.ok(!ids(open).includes('Q-c') && !ids(open).includes('Q-d'))
    }],
    ['[R14-T3] R-22: asks opened at the same time keep their stored order', () => {
      const asks = [askOf('Q-x', 'open', '2026-08-04T10:00:00Z'), askOf('Q-y', 'open', '2026-08-04T10:00:00Z'), askOf('Q-w', 'open', '2026-08-01T10:00:00Z')]
      assert.deepEqual(ids(sortAsks(asks).open), ['Q-w', 'Q-x', 'Q-y'])
    }],
    ['[R14-T4] R-22: opening times are compared as instants across time zones', () => {
      const asks = [askOf('Q-n', 'open', '2026-08-03T23:00:00-02:00'), askOf('Q-m', 'open', '2026-08-04T00:30:00Z')]
      assert.deepEqual(ids(sortAsks(asks).open), ['Q-m', 'Q-n'])
    }],
    ['[R14-T5] R-22: no asks give two empty groups', () => {
      assert.deepEqual(sortAsks([]), { open: [], closed: [] })
    }],
    ['[R14-T6] R-22: sortAsks does not reorder its input', () => {
      const asks = fourAsks()
      sortAsks(asks)
      assert.deepEqual(ids(asks), ['Q-a', 'Q-b', 'Q-c', 'Q-d'])
    }],
    ['[R14-X1] R-22: an ask with no readable opening time sorts after the dated ones', () => {
      const asks = [askOf('Q-u', 'open', 'soon'), askOf('Q-v', 'open', '2026-08-04T10:00:00Z')]
      assert.deepEqual(ids(sortAsks(asks).open), ['Q-v', 'Q-u'])
    }]
  ]
}

const NO_FILTER = { text: '', statuses: [] as string[], lanes: [] as string[], openAsksOnly: false }

function step15Checks(): Definition[] {
  const ids = (items: { id: string }[]): string[] => items.map((item) => item.id)
  const sorted = (view: RoadmapView, sort?: { column: string; direction: 'asc' | 'desc' }): string[] =>
    ids(sortItems(view.items, view.lanes, view.columns, sort))
  const filtered = (filter: Partial<typeof NO_FILTER>): string[] => ids(filterItems(release2().items, { ...NO_FILTER, ...filter }))
  return [
    ['[R15-T1] R-23: with no sort, items come in the graph\'s reading order', () => {
      assert.deepEqual(sorted(release2()), ['C1', 'C2', 'C3', 'C4', 'P1', 'P2', 'P3', 'O0', 'O1', 'O2', 'O3'])
    }],
    ['[R15-T2] R-23: with no sort, an item that has no node is still listed', () => {
      const view = release2((data) => {
        (data.items as Rec[]).push({ ...(data.items as Rec[])[0], id: 'Z1', lane: 'cart', column: 'someday', cell_index: 0 })
      })
      const order = sorted(view)
      assert.equal(order.length, 12)
      assert.ok(order.indexOf('Z1') > order.indexOf('C4') && order.indexOf('Z1') < order.indexOf('P1'), order.join(','))
    }],
    ['[R15-T3] R-23: sorting by status ascending follows the status bar order, ties in reading order', () => {
      assert.deepEqual(sorted(release2(), { column: 'status', direction: 'asc' }), ['C1', 'P1', 'O0', 'C2', 'P2', 'O1', 'C3', 'C4', 'O2', 'O3', 'P3'])
    }],
    ['[R15-T4] R-23: sorting by status descending reverses the status groups', () => {
      const order = sorted(release2(), { column: 'status', direction: 'desc' })
      assert.equal(order[0], 'P3')
      assert.deepEqual([...order.slice(-3)].sort(), ['C1', 'O0', 'P1'])
    }],
    ['[R15-T5] R-23: sorting by lane uses the lane index, not the lane name', () => {
      const view = release2()
      const order = sorted(view, { column: 'lane', direction: 'asc' })
      const laneOfId = new Map(view.items.map((item) => [item.id, item.lane]))
      const last = (lane: string): number => Math.max(...order.map((id, index) => (laneOfId.get(id) === lane ? index : -1)))
      const first = (lane: string): number => order.findIndex((id) => laneOfId.get(id) === lane)
      assert.ok(last('cart') < first('payments'), order.join(','))
      assert.ok(last('payments') < first('ops'), order.join(','))
    }],
    ['[R15-T6] R-23: sorting by id gives id order', () => {
      assert.deepEqual(sorted(release2(), { column: 'id', direction: 'asc' }), ['C1', 'C2', 'C3', 'C4', 'O0', 'O1', 'O2', 'O3', 'P1', 'P2', 'P3'])
    }],
    ['[R15-T7] R-23: sortItems does not reorder its input', () => {
      const view = release2()
      sortItems(view.items, view.lanes, view.columns, { column: 'id', direction: 'desc' })
      assert.deepEqual(ids(view.items), ['C1', 'P1', 'O0', 'C2', 'C3', 'C4', 'P2', 'O1', 'P3', 'O2', 'O3'])
    }],
    ['[R15-T8] R-23: the text filter matches titles ignoring case', () => {
      assert.deepEqual(filtered({ text: 'promo' }), ['C2', 'C4'])
      assert.deepEqual(filtered({ text: 'PROMO' }), ['C2', 'C4'])
    }],
    ['[R15-T9] R-23: the text filter matches ids', () => {
      assert.deepEqual(filtered({ text: 'o2' }), ['O2'])
    }],
    ['[R15-T10] R-23: the status filter keeps any of the chosen statuses', () => {
      assert.deepEqual(filtered({ statuses: ['idea'] }), ['O2', 'O3'])
    }],
    ['[R15-T11] R-23: the lane filter keeps any of the chosen lanes', () => {
      assert.deepEqual(filtered({ lanes: ['ops'] }), ['O0', 'O1', 'O2', 'O3'])
    }],
    ['[R15-T12] R-23: open asks only keeps items with an open ask and never an answered one', () => {
      const result = filtered({ openAsksOnly: true })
      assert.deepEqual(result, ['C4', 'P2'])
      assert.ok(!result.includes('P1'))
    }],
    ['[R15-T13] R-23: conditions combine', () => {
      assert.deepEqual(filtered({ text: 'gift', lanes: ['payments'] }), ['P2'])
      assert.deepEqual(filtered({ text: 'promo', lanes: ['payments'] }), [])
    }],
    ['[R15-T14] R-23: an empty filter keeps every item in input order', () => {
      assert.deepEqual(filtered({}), ['C1', 'P1', 'O0', 'C2', 'C3', 'C4', 'P2', 'O1', 'P3', 'O2', 'O3'])
    }],
    ['[R15-X1] R-23: the other table columns sort by title, horizon, size, column and feature', () => {
      const view = release2()
      assert.deepEqual(sorted(view, { column: 'title', direction: 'asc' }).slice(0, 3), ['C3', 'C1', 'O0'])
      assert.deepEqual(sorted(view, { column: 'horizon', direction: 'asc' }).slice(-2), ['O2', 'O3'])
      assert.deepEqual(sorted(view, { column: 'size', direction: 'asc' }).slice(0, 3), ['O0', 'O2', 'O3'])
      assert.deepEqual(sorted(view, { column: 'column', direction: 'desc' }).slice(0, 2), ['O2', 'O3'])
      assert.deepEqual(sorted(view, { column: 'feature', direction: 'desc' }).slice(0, 2), ['P1', 'C1'])
      assert.deepEqual(sorted(view, { column: 'nope', direction: 'asc' }), sorted(view))
    }],
    ['[R15-X2] R-23: the dependencies and markers columns sort too', () => {
      const view = release2()
      const byId = new Map(view.items.map((item) => [item.id, item]))
      const deps = (id: string): number => (byId.get(id)?.depends_on.length ?? 0) + (byId.get(id)?.soft_depends_on.length ?? 0)
      const ascending = sorted(view, { column: 'depends_on', direction: 'asc' }).map(deps)
      assert.ok(ascending.some((count) => count > 0), ascending.join(','))
      assert.deepEqual(ascending, [...ascending].sort((a, b) => a - b))
      assert.deepEqual(sorted(view, { column: 'depends_on', direction: 'desc' }).map(deps), [...ascending].sort((a, b) => b - a))
      const marked = (id: string): number => (byId.get(id)?.factory_run ? 100 : 0) + (byId.get(id)?.open_asks.length ?? 0)
      const markers = sorted(view, { column: 'markers', direction: 'desc' }).map(marked)
      assert.ok(markers[0] > 0, markers.join(','))
      assert.deepEqual(markers, [...markers].sort((a, b) => b - a))
    }]
  ]
}

function step16Checks(): Definition[] {
  return [
    ['[R16-T1] a read for an earlier key is dropped, whichever finishes first', () => {
      const guard = createReadGuard()
      const first = guard.start('a')
      const second = guard.start('b')
      assert.deepEqual([second(), first()], [true, false])
      const third = guard.start('c')
      const fourth = guard.start('d')
      assert.deepEqual([third(), fourth()], [false, true])
    }],
    ['[R16-T2] overlapping reads of one key: an older one never replaces a newer one', () => {
      const guard = createReadGuard()
      const older = guard.start('a')
      const newer = guard.start('a')
      assert.deepEqual([newer(), older()], [true, false])
    }],
    ['[R16-T3] reads of one key that finish in order all show, so constant refetching still updates the view', () => {
      const guard = createReadGuard()
      const reads = [guard.start('a'), guard.start('a'), guard.start('a')]
      assert.deepEqual(reads.map((shouldShow) => shouldShow()), [true, true, true])
    }],
    ['[R16-T4] going back to a key waits for its new read', () => {
      const guard = createReadGuard()
      const old = guard.start('a')
      guard.start('b')
      const current = guard.start('a')
      assert.deepEqual([old(), current()], [false, true])
    }]
  ]
}

function allChecks(): Definition[] {
  return [
    ...step1Checks(), ...step2Checks(), ...step3Checks(), ...step4Checks(), ...step5Checks(), ...step6Checks(), ...step7Checks(),
    ...step8Checks(), ...step9Checks(), ...step10Checks(), ...step11Checks(), ...step12Checks(), ...step13Checks(), ...step14Checks(),
    ...step15Checks(), ...step16Checks()
  ]
}

async function main(): Promise<void> {
  const filter = process.argv.slice(2).find((arg) => /^R\d+$/.test(arg))
  const definitions = allChecks().filter(([name]) => !filter || name.startsWith(`[${filter}-`))
  const checks = await runChecks(definitions)
  await Promise.all(TEMP_DIRS.map((dir) => rm(dir, { recursive: true, force: true })))
  for (const check of checks) {
    console.log(`[${check.pass ? 'PASS' : 'FAIL'}] ${check.id} -- ${check.description}`)
    if (check.detail) console.log(`       ${check.detail}`)
  }
  const passed = checks.filter((check) => check.pass).length
  console.log(JSON.stringify({ harness: 'roadmap', passed, total: checks.length }))
  if (passed !== checks.length) process.exitCode = 1
}

main().catch((error: unknown) => {
  console.error('roadmap harness crashed:', error instanceof Error ? error.message : String(error))
  process.exitCode = 1
})
