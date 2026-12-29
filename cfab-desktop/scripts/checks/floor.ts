import assert from 'node:assert/strict'
import { mkdtempSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { Floor, type FloorSources } from '../../src/main/store/floor'
import { StoreReader } from '../../src/main/store/StoreReader'
import { getRuns } from '../../src/main/store/loaders/factory'
import { getEpic, getEpics, getFeature } from '../../src/main/store/loaders/planning'
import { NODE_FACES, botsOnCard } from '../../src/shared/bots/botWork'
import {
  FLOOR_COLUMNS, botsOnNode, cardLine, columnOf, floorOf, keepUnchanged, notConnectedLine, stateLine,
  type FloorColumn, type FloorData, type FloorFeature, type FloorView
} from '../../src/shared/bots/columns'
import { botOfCard } from '../../src/shared/bots/smallCard'
import { BOTS_VIEWS, botsViewOf } from '../../src/shared/bots/views'
import { paced } from '../../src/shared/paced'
import type { BotLink, SessionInfo } from '../../src/shared/ipc'
import type { FactoryRunRef, Feature } from '../../src/shared/types/planning'
import type { ThrowawayAccount } from '../throwawayAccount'
import { HandClock } from './doubles'
import { drawn } from './drawn'
import { aBot, aBotsRun, DAY, DESKTOP_ROOT, HOUR, stamp, T0 } from './fixtures'
import { allRows, facts, factsOfRow } from './nextStep'
import { until } from './notifications'
import type { Definition } from './runner'
import { putFile } from './startLab'

const EPIC = 'store-ops'
const sourceOf = (path: string): string => readFileSync(join(DESKTOP_ROOT, 'src/renderer', path), 'utf8')

const aRun = (over: Partial<FactoryRunRef> = {}): FactoryRunRef => ({
  run_id: 'r1', plan_slug: 'plan-a', status: 'completed', pipeline_version: 'v2', completed_at: '2026-12-20T09:00:00Z',
  qc_report_path: '', triage_report_path: '', manual_test_suite_path: '', manual_test_count: 0, ...over
})
const signed = (outcome: string): Pick<FactoryRunRef, 'sign_off'> => ({ sign_off: { outcome, signed_at: '2026-12-20T10:00:00Z' } as FactoryRunRef['sign_off'] })
const [aPlan] = facts().feature.plans
const FRD_ONLY: Partial<Feature> = { rds: [], plans: [] }
const EXECUTED: Partial<Feature> = { status: 'executed', plans: [{ ...aPlan, executed: true }], factory_runs: [aRun(signed('approved'))] }
const RUNNING = [{ run_id: 'r2', status: 'running' as const, epic_slug: EPIC, feature_slug: 'stock-alerts' }]
const columnWith = (feature: Partial<Feature>, runs: typeof RUNNING = []): FloorColumn => columnOf(facts(feature, runs))

/** FRD, RD, plan, run, sign-off, mark, folder; a star stands for each value. By the list of columns, first match first. */
const COLUMNS: [string, FloorColumn][] = [
  ['* * * pending|running|paused * * *', 'factory'],
  ['* * yes completed|failed|cancelled none|changes-requested * *', 'review'],
  ['* * yes completed|failed|cancelled approved * *', 'plan'],
  ['* * yes none * * *', 'plan'],
  ['* yes no none|completed|failed|cancelled * * *', 'rd'],
  ['* no no none|completed|failed|cancelled * * *', 'idea']
]

const at = (slug: string, over: Partial<Feature> = {}, more: Partial<FloorFeature> = {}): FloorFeature => {
  const { feature } = facts({ slug, name: slug, ...over })
  const entry = { epic: EPIC, feature, runs: [], next: null, changed: T0, planFinished: null, run: null, ...more }
  return { ...entry, column: more.column ?? columnOf({ epic: entry.epic, feature, runs: [] }) }
}
const link = (over: Partial<BotLink>): BotLink => ({ kind: 'feature', epic: EPIC, title: null, epicTitle: 'Store Ops', here: true, inBranch: true, ...over }) as BotLink
const bot = (id: string, over: Partial<SessionInfo> = {}): SessionInfo => aBot({ id, name: id, ...over })
const on = (id: string, feature: string, over: Partial<SessionInfo> = {}, epic = EPIC): SessionInfo => bot(id, { link: link({ epic, feature }), ...over })
const epicOf = (slug: string, changed = T0): FloorData['epics'][number] => ({ slug, name: slug, changed })
const floor = (data: FloorData, bots: SessionInfo[] = [], query = '', showsFinished = false): FloorView => floorOf(data, bots, query, showsFinished)
const cardsOf = (view: FloorView): FloorView['rows'][number]['columns'][FloorColumn] => view.rows.flatMap(({ columns }) => FLOOR_COLUMNS.flatMap(({ key }) => columns[key]))
const namesOf = (view: FloorView): string[] => cardsOf(view).map(({ entry }) => entry.feature.slug)
const rowsOf = (view: FloorView): string[] => view.rows.map(({ epic }) => epic.slug)

/** A store on disk, and how often each of its features is read. */
class FloorLab {
  readonly store: string
  readonly read: string[] = []
  readonly floor: Floor
  /** No feature is there before this has passed. */
  hold: Promise<void> = Promise.resolve()

  constructor(account: ThrowawayAccount, epics: { slug: string; status?: string; features: string[] }[]) {
    this.store = mkdtempSync(join(account.root, 'floor-'))
    putFile(join(this.store, 'planning/epics.json'), JSON.stringify({ epics: epics.map(({ slug, status = 'active' }) => ({ slug, name: slug, status })) }))
    for (const { slug, status = 'active', features } of epics) {
      putFile(join(this.store, `planning/epics/${slug}/epic.json`), JSON.stringify({ slug, name: slug, status, features: features.map((each) => ({ slug: each, name: each, status: 'defined' })) }))
      for (const each of features) this.put(slug, each)
    }
    const sources: FloorSources = {
      cfabDir: async () => this.store, epics: () => getEpics(this.store), epic: (slug) => getEpic(this.store, slug), runs: () => getRuns(this.store),
      feature: (epic, slug) => {
        this.read.push(slug)
        const found = getFeature(this.store, epic, slug)
        return this.hold.then(() => found)
      }
    }
    this.floor = new Floor(sources)
  }

  pathOf(epic: string, slug: string): string {
    return join(this.store, `planning/epics/${epic}/features/${slug}/feature.json`)
  }

  put(epic: string, slug: string, over: Record<string, unknown> = {}): void {
    putFile(this.pathOf(epic, slug), JSON.stringify({ slug, name: slug, status: 'defined', updated_at: stamp(T0), factory_runs: [], ...over }))
  }

  putRun(id: string, feature: string): void {
    putFile(join(this.store, 'factory/runs', id, 'run-state.json'), JSON.stringify({ run_id: id, status: 'completed', phase: 'done', epic_slug: EPIC, feature_slug: feature, started_at: stamp(T0) }))
  }

  files(): [string, number, number, string][] {
    return readdirSync(this.store, { recursive: true, withFileTypes: true }).filter((entry) => entry.isFile()).map((entry) => {
      const path = join(entry.parentPath, entry.name)
      const { size, mtimeMs } = statSync(path)
      return [path, size, mtimeMs, readFileSync(path, 'utf8')]
    })
  }
}

const FIVE_HUNDRED = Array.from({ length: 500 }, (_, number) => `f${number}`)

const roadmapView = {
  epic: EPIC, slug: 'launch', name: 'Launch', lanes: [{ id: 'shop', name: 'Shop', subtitle: null, index: 0 }], horizons: ['now'], columns: ['now'], issues: [], asks: [],
  items: [{
    id: 'S-1', title: 'Cart sync', lane: 'shop', horizon: 'now', order: 1, size: null, note: null, brief: null, depends_on: [], soft_depends_on: [], feature: 'cart-sync', stub_status: null,
    status: 'planned', column: 'now', cell_index: 0, blocked_by: [], open_asks: [], feature_name: 'Cart sync', feature_status: 'defined', feature_size: null, latest_run: null, factory_run: null
  }]
}
const drawRoadmap = (bots?: SessionInfo[]): string =>
  drawn('planning/roadmap/RoadmapGraph', 'RoadmapGraph', { view: roadmapView, hiddenLanes: [], landedCollapsed: false, selectedItem: null, onSelectItem: () => {}, ...(bots ? { bots } : {}) })
const NODE = { kind: 'feature' as const, epicSlug: EPIC, slug: 'cart-sync', name: 'Cart sync', status: 'defined', entering: false }
const drawNode = (bots: SessionInfo[], slug = NODE.slug): string => drawn('planning/EpicNode', 'EpicNode', { data: { ...NODE, slug }, selected: false }, { bots, inside: 'graph' })
const drawPage = (view: string): string =>
  drawn('bots/BotsPage', 'BotsPage', { params: { view }, api: { isVisible: true, onDidVisibilityChange: () => ({ dispose: () => {} }), updateParameters: () => {} } })
const buttonShown = (page: string): string | undefined => /cfab-segmented__btn--active" title="([^"]*)"/.exec(page)?.[1]
const faceIn = (picture: string, id: string): string | undefined => {
  const from = picture.indexOf(`data-bot-face="${id}"`)
  return from < 0 ? undefined : /<svg[^>]*cfab-bot-face"[\s\S]*?<\/svg>/.exec(picture.slice(from))?.[0].replace(/ (width|height)="\d+"/g, '')
}

export function floorChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R15-T1] a feature stands in the column of its stored state', () => {
      assert.deepEqual([
        columnWith(FRD_ONLY), columnWith({ plans: [] }), columnWith({}), columnWith({}, RUNNING), columnWith({ factory_runs: [aRun()] }), columnWith(EXECUTED)
      ], ['idea', 'rd', 'plan', 'factory', 'review', 'done'])
    }],
    ['[R15-T2] the first column that fits is taken', () => {
      const paused = facts(EXECUTED, [{ ...RUNNING[0] }])
      assert.deepEqual([
        columnWith({ ...EXECUTED, factory_runs: [aRun(signed('approved')), aRun({ run_id: 'r9', completed_at: '2026-12-22T09:00:00Z' })] }),
        columnWith({ ...EXECUTED, plans: [...EXECUTED.plans ?? [], { ...aPlan, slug: 'plan-b' }], factory_runs: [...EXECUTED.factory_runs ?? [], aRun({ run_id: 'r2', plan_slug: 'plan-b', status: 'running', completed_at: undefined })] }),
        columnOf(paused)
      ], ['review', 'factory', 'factory'])
    }],
    ['[R15-T3] a run with changes requested stays in Review, one from before reviews does not', () => {
      const old = aRun({ pipeline_version: undefined })
      assert.deepEqual([columnWith({ ...EXECUTED, factory_runs: [aRun(signed('changes-requested'))] }), columnWith({ ...EXECUTED, factory_runs: [old] })], ['review', 'done'])
    }],
    ['[R15-T4] the expected column is right for every combination', () => {
      const fits = (row: string[], pattern: string): boolean => pattern.split(' ').every((values, place) => values === '*' || values.split('|').includes(row[place]))
      const rows = allRows()
      assert.ok(rows.length > 500)
      for (const row of rows) {
        const found = COLUMNS.filter(([pattern]) => fits(row, pattern))
        assert.equal(found.length, 1, row.join(' '))
        assert.equal(columnOf(factsOfRow(row)), found[0][1], row.join(' '))
      }
    }],
    ['[R15-T5] what a bot is doing does not move a feature', () => {
      const planner = on('p', 'cart-sync', { look: 'working', step: 'rd', doing: 'Writing the RD' })
      const before = floor({ epics: [epicOf(EPIC)], features: [at('cart-sync', FRD_ONLY)] }, [planner])
      assert.deepEqual(before.rows[0].columns.idea.map(({ bots }) => bots.map(({ id }) => id)), [['p']])
      const after = floor({ epics: [epicOf(EPIC)], features: [at('cart-sync', { plans: [] })] }, [planner])
      assert.deepEqual([after.rows[0].columns.idea.length, after.rows[0].columns.rd.length], [0, 1])
    }],
    ['[R15-T6] a dev FRD stands under Idea with its label', () => {
      const data = { epics: [epicOf(EPIC)], features: [at('tidy-up', { ...FRD_ONLY, type: 'dev_frd' })] }
      assert.equal(floor(data).rows[0].columns.idea[0].entry.feature.type, 'dev_frd')
      assert.match(sourceOf('bots/Floor.tsx'), /feature\.type === 'dev_frd' && <span className="cfab-floor-card__label">Dev FRD<\/span>/)
    }],
    ['[R15-T7] a card\'s line says the state when no bot is there', () => {
      const lines = [
        at('a', { ...FRD_ONLY, frd_content: '' }), at('b', FRD_ONLY), at('c', { plans: [] }), at('d', {}, { planFinished: T0 - 2 * HOUR }),
        at('e', { factory_runs: [aRun()] }), at('f', { factory_runs: [aRun(signed('changes-requested'))] }), at('g', EXECUTED)
      ].map((entry) => cardLine(entry, [], T0))
      assert.deepEqual(lines, ['No FRD yet', 'FRD ready', 'RD finished', 'Plan finished 2 h ago', 'Run finished', 'Changes requested', 'Executed'])
      assert.equal(stateLine(at('h', {}, { column: 'factory', run: { done: 3, total: 9, paused: true } }), T0), 'Its run is paused')
    }],
    ['[R15-T8] a card\'s line says what its bot does or needs', () => {
      const entry = at('cart-sync')
      const lines = [
        on('p', 'cart-sync', { look: 'waiting', need: 'stopped-turn' }), on('q', 'cart-sync', { look: 'waiting', need: 'permission' }),
        on('f', 'cart-sync', { job: 'factory', look: 'working', run: aBotsRun({ done: 7, total: 12 }) })
      ].map((each) => cardLine(entry, [each], T0))
      assert.deepEqual(lines, ['Waiting for you', 'Needs permission', 'Building, 7 of 12'])
      assert.equal(cardLine(at('d', {}, { planFinished: T0 - 2 * HOUR }), [on('r', 'd')], T0), 'Plan finished 2 h ago')
    }],
    ['[R15-T9] epics with a bot come first, then the latest change', () => {
      const data = {
        epics: [epicOf('a', T0), epicOf('b', T0 - 7 * DAY), epicOf('c', T0 - DAY)],
        features: [at('fa', {}, { epic: 'a', changed: T0 }), at('fb', {}, { epic: 'b', changed: T0 - 7 * DAY }), at('fc', {}, { epic: 'c', changed: T0 - DAY })]
      }
      assert.deepEqual(rowsOf(floor(data, [on('p', 'fb', {}, 'b')])), ['b', 'a', 'c'])
    }],
    ['[R15-T10] finished epics without a bot are folded into the last line', () => {
      const done = ['e1', 'e2', 'e3', 'e4', 'e5', 'e6', 'with-bot']
      const data = {
        epics: [...done, 'open'].map((slug) => epicOf(slug)),
        features: [...done.map((epic) => at(`f-${epic}`, EXECUTED, { epic })), at('f-open', {}, { epic: 'open' })]
      }
      const bots = [on('r', 'f-with-bot', {}, 'with-bot')]
      const view = floor(data, bots)
      assert.deepEqual([rowsOf(view), view.finished], [['with-bot', 'open'], '6 epics are finished. Show them'])
      const all = floor(data, bots, '', true)
      assert.deepEqual([all.rows.length, all.finished], [8, null])
    }],
    ['[R15-T11] an archived epic is not on the Floor', async () => {
      const lab = new FloorLab(account, [{ slug: 'old', status: 'archived', features: ['a'] }, { slug: EPIC, features: ['b'] }])
      const { epics, features } = await lab.floor.read()
      assert.deepEqual([epics.map(({ slug }) => slug), features.map(({ feature }) => feature.slug)], [[EPIC], ['b']])
    }],
    ['[R15-T12] Done shows three and counts the rest', () => {
      const done = (epic: string, count: number): FloorFeature[] => Array.from({ length: count }, (_, number) => at(`${epic}${number}`, EXECUTED, { epic, changed: T0 + number }))
      const { rows } = floor({ epics: [epicOf('a'), epicOf('b')], features: [...done('a', 15), ...done('b', 3)] }, [], '', true)
      const found = rows.map(({ columns, more }) => [columns.done.map(({ entry }) => entry.feature.slug), more])
      assert.deepEqual(found, [[['a14', 'a13', 'a12'], '+12 more'], [['b2', 'b1', 'b0'], null]])
    }],
    ['[R15-T13] every connected bot stands somewhere exactly once', () => {
      const data = {
        epics: [epicOf(EPIC)],
        features: [at('cart-sync'), ...['d1', 'd2', 'd3', 'd4'].map((slug, number) => at(slug, EXECUTED, { changed: T0 + number }))]
      }
      const project = link({ kind: 'project', epic: undefined, project: 'storefront' })
      const bots = [
        on('feature', 'cart-sync'), bot('run', { job: 'factory', link: link({ kind: 'run', feature: 'cart-sync', runId: 'r1' }) }), bot('epic', { link: link({ kind: 'epic' }) }),
        bot('roadmap', { link: link({ kind: 'roadmap', roadmap: 'launch' }) }), bot('knowledge', { job: 'knowledge', link: project }), bot('index', { job: 'index', link: project }),
        on('hidden', 'd1'), bot('branch', { link: link({ feature: 'elsewhere', inBranch: false }) }), bot('no-work'), bot('no-job', { job: null })
      ]
      const view = floor(data, bots)
      const places = [...cardsOf(view).flatMap((card) => card.bots), ...view.knowledge.flatMap((card) => card.bots), ...view.elsewhere].map(({ id }) => id)
      assert.deepEqual([...places].sort(), bots.map(({ id }) => id).sort())
      assert.deepEqual(view.elsewhere.map(({ id }) => id).sort(), ['branch', 'epic', 'hidden', 'no-job', 'no-work', 'roadmap'])
      assert.deepEqual(view.knowledge.map((card) => card.bots.map(({ id }) => id).sort()), [['index', 'knowledge']])
    }],
    ['[R15-T14] bots that are not connected are counted apart', () => {
      const view = floor({ epics: [epicOf(EPIC)], features: [at('cart-sync')] }, [on('a', 'cart-sync', { look: 'not-connected' }), bot('b', { look: 'not-connected' })])
      assert.deepEqual([view.notConnected.length, cardsOf(view)[0].bots, view.elsewhere], [2, [], []])
      assert.match(notConnectedLine(view.notConnected), /^2 bots are not connected/)
      assert.deepEqual((['planner', 'knowledge', null] as const).map((job) => notConnectedLine([{ job }])), ['planner', 'knowledge bot', 'bot'].map((called) =>
        `1 ${called} is not connected, because it was started without the helper.`))
    }],
    ['[R15-T15] the search finds bots and work', () => {
      const data = { epics: [epicOf(EPIC)], features: [at('stock-alerts', { name: 'Stock Alerts' }), at('cart-sync', { name: 'Cart Sync' })] }
      const bots = [on('blue', 'cart-sync')]
      assert.deepEqual(['stock', 'blue'].map((query) => namesOf(floor(data, bots, query))), [['stock-alerts'], ['cart-sync']])
    }],
    ['[R15-T16] the whole Floor is one read', async () => {
      const lab = new FloorLab(account, [{ slug: EPIC, features: FIVE_HUNDRED }])
      for (const slug of FIVE_HUNDRED.slice(0, 50)) lab.putRun(`run-${slug}`, slug)
      const [data, same] = await Promise.all([lab.floor.read(), lab.floor.read()])
      assert.equal(data, same)
      assert.deepEqual([data.features.length, lab.read.length, new Set(lab.read).size], [500, 500, 500])
      const screen = ['bots/Floor.tsx', 'bots/useFloor.ts'].map(sourceOf).join('\n')
      assert.deepEqual(screen.match(/window\.cfab\.store\.\w+/g), ['window.cfab.store.getFloor'])
      assert.doesNotMatch(screen, /useKnownRuns|useFeature|useEpic|<NextStepButton/)
    }],
    ['[R15-T17] after one change only that feature is read again', async () => {
      const lab = new FloorLab(account, [{ slug: EPIC, features: FIVE_HUNDRED }])
      const first = await lab.floor.read()
      lab.read.length = 0
      lab.put(EPIC, 'f7', { rds: [{ slug: '1-rd', name: 'RD', status: 'complete' }] })
      const second = await lab.floor.read()
      assert.deepEqual(lab.read, ['f7'])
      const changed = (before: FloorData, now: FloorData): string[] => now.features.filter((entry, place) => entry !== before.features[place]).map(({ feature }) => feature.slug)
      assert.deepEqual(changed(first, second), ['f7'])
      assert.deepEqual(changed(first, keepUnchanged(first, structuredClone(second))), ['f7'])
    }],
    ['a read that is asked for while one runs begins after it and has the last change', async () => {
      const lab = new FloorLab(account, [{ slug: EPIC, features: ['a'] }])
      let pass = (): void => {}
      lab.hold = new Promise((resolve) => { pass = resolve })
      const early = lab.floor.read()
      await until(() => lab.read.length === 1)
      lab.put(EPIC, 'a', { status: 'executed' })
      const late = [lab.floor.read(), lab.floor.read()]
      pass()
      await early
      const [one, other] = await Promise.all(late)
      assert.equal(one, other)
      assert.equal(one.features[0].column, 'done')
    }],
    ['what is dropped while a feature is read is not kept', async () => {
      const lab = new FloorLab(account, [{ slug: EPIC, features: ['a'] }])
      let pass = (): void => {}
      lab.hold = new Promise((resolve) => { pass = resolve })
      const early = lab.floor.read()
      await until(() => lab.read.length === 1)
      lab.floor.dropForTopic(`planning/${EPIC}/roadmaps/launch`)
      pass()
      await early
      await lab.floor.read()
      assert.deepEqual(lab.read, ['a', 'a'])
    }],
    ['a click on every face of the Floor opens the small card', () => {
      const faces = sourceOf('bots/Floor.tsx').match(/<BotFaces [^\n]*/g) ?? []
      assert.equal(faces.length, 2)
      for (const each of faces) assert.match(each, / work=\{/)
      const alone = bot('no-work')
      assert.deepEqual([alone, bot('other')].map((each) => botOfCard({ id: 'no-work', work: { kind: 'bot', id: 'no-work' }, at: { x: 0, y: 0 } }, [each])), [alone, undefined])
    }],
    ['[R15-T18] the Floor is read at most twice a second', async () => {
      const clock = new HandClock(T0)
      const reads: number[] = []
      const pace = paced(() => reads.push(clock.now() - T0), 500, clock)
      for (let change = 0; change < 10; change += 1) {
        pace.ask()
        await clock.advance(100)
      }
      await clock.advance(1000)
      assert.ok(reads.filter((time) => time < 1000).length <= 2, String(reads))
      assert.ok((reads.at(-1) ?? 0) >= 900)
      assert.equal(clock.pending(), 0)
    }],
    ['[R15-T19] a feature that cannot be read does not take the others away', async () => {
      const lab = new FloorLab(account, [{ slug: EPIC, features: ['a', 'b', 'c'] }])
      putFile(lab.pathOf(EPIC, 'b'), '{"slug": "b", ')
      const { features } = await lab.floor.read()
      assert.deepEqual(features.map(({ feature, column }) => [feature.slug, column]), [['a', 'idea'], ['c', 'idea']])
    }],
    ['[R15-T20] the read of the Floor writes nothing', async () => {
      const lab = new FloorLab(account, [{ slug: EPIC, features: ['a', 'b'] }])
      lab.putRun('r1', 'a')
      const before = lab.files()
      const reader = new StoreReader({ getCfabDir: async () => lab.store })
      for (let time = 0; time < 3; time += 1) assert.equal((await reader.getFloor()).features.length, 2)
      assert.deepEqual(lab.files(), before)
    }],
    ['[R15-T21] the three views stand in their order and old layouts open as before', () => {
      assert.deepEqual(BOTS_VIEWS.map(({ label }) => label), ['Crew', 'Floor', 'Wall'])
      assert.deepEqual(['crew', 'wall', 'ended'].map(botsViewOf), ['crew', 'wall', 'ended'])
      assert.deepEqual(['crew', 'floor', 'wall', 'ended'].map((view) => buttonShown(drawPage(view))), ['Crew', 'Floor', 'Wall', 'Crew'])
    }],
    ['[R15-T22] a view nobody knows opens Crew', () => {
      assert.deepEqual(['garden', undefined, 7].map(botsViewOf), ['crew', 'crew', 'crew'])
      assert.equal(buttonShown(drawPage('garden')), 'Crew')
      assert.match(readFileSync(join(DESKTOP_ROOT, 'src/main/WindowManager.ts'), 'utf8'), /bots: \{ view: botsViewOf\(view\), id \}/)
      assert.match(sourceOf('workbench/botsPage.ts'), /const view = botsViewOf\(wanted\)/)
    }],
    ['[M-27] a card on the Floor says how many helpers its bot has', () => {
      const helpers = ['a', 'b'].map((id) => ({ id, title: '', since: 0 }))
      const heads = drawn('bots/HelperHeads', 'HelperHeads', { bot: bot('p', { helpers }) })
      assert.match(heads, /<span aria-hidden="true"[\s\S]*<\/span><span>2 helpers<\/span>/)
      assert.doesNotMatch(heads, /<button|role="img"/)
      assert.equal(sourceOf('bots/Floor.tsx').match(/<HelperHeads /g)?.length, 2)
    }],
    ['[R15-T23] faces do not change a graph node\'s size', () => {
      const pictures = [0, 1, 2, 5].map((count) => drawNode(Array.from({ length: count }, (_, number) => on(`b${number}`, 'cart-sync'))))
      assert.deepEqual(pictures.map((picture) => picture.match(/data-bot-face/g)?.length ?? 0), [0, 1, 2, NODE_FACES])
      assert.match(pictures[3], />\+3</)
      for (const picture of pictures) assert.equal(picture.match(/cfab-planning-node__bots/g)?.length, 1)
      const rule = /\.cfab-planning-node__bots \{([^}]*)\}/.exec(sourceOf('planning/planningGraph.css'))?.[1] ?? ''
      for (const fixed of [/ width: \d+px/, / height: \d+px/, /flex-shrink: 0/, /overflow: hidden/]) assert.match(rule, fixed)
    }],
    ['[R15-T24] a roadmap\'s node has its faces beside it and not inside', () => {
      const picture = drawRoadmap([on('p', 'cart-sync', { look: 'waiting', need: 'stopped-turn' })])
      const [node, faces] = [picture.indexOf('data-item="S-1"'), picture.indexOf('cfab-roadmap-faces"')]
      assert.ok(node > 0 && node < faces)
      const between = picture.slice(picture.lastIndexOf('<g', node), picture.lastIndexOf('<g', faces))
      assert.equal(between.match(/<g[ >]/g)?.length, between.match(/<\/g>/g)?.length)
      assert.match(picture.slice(faces), /role="button"[^>]*aria-label="[^"]*[Pp]lanner[^"]*waiting/)
    }],
    ['[R15-T25] an exported picture has no faces', () => {
      const picture = drawRoadmap()
      assert.match(picture, /data-item="S-1"/)
      assert.doesNotMatch(picture, /cfab-roadmap-faces|cfab-bot-face/)
      assert.match(sourceOf('planning/roadmap/roadmap.css'), /@media print \{\s*\.cfab-roadmap-faces \{\s*display: none;/)
    }],
    ['[R15-T26] a planner on an RD has the same look in both graphs and in Crew', () => {
      const planner = on('p', 'cart-sync', { step: 'rd', look: 'waiting', need: 'stopped-turn' })
      const wanted = drawn('bots/BotFace', 'BotFace', { job: 'planner', look: 'waiting', need: 'stopped-turn', size: 18, isHidden: true }).replace(/ (width|height)="\d+"/g, '')
      assert.deepEqual(botsOnCard([planner]).rds, [planner])
      const row = drawn('bots/BotFaces', 'BotFaces', { bots: botsOnCard([planner]).rds })
      const shapes = (face: string | undefined): string | undefined => face?.replace(/ class="[^"]*"/g, '')
      for (const picture of [drawNode([planner]), drawRoadmap([planner]), row]) assert.equal(shapes(faceIn(picture, 'p')), shapes(wanted))
      const menu = { act: () => {}, openMenu: () => {}, canOpen: () => true, reasons: {} }
      const crew = drawn('bots/CrewCards', 'NeedsYouCard', { bot: planner, menu })
      assert.match(crew, /aria-label="[^"]*[Pp]lanner[^"]*waiting/)
    }],
    ['[R15-T27] a bot that moves on leaves the graph\'s node', () => {
      const [before, after] = [[on('p', 'cart-sync')], [on('p', 'stock-alerts')]]
      const shown = (bots: SessionInfo[]): number[] => ['cart-sync', 'stock-alerts'].map((slug) => drawNode(bots, slug).match(/data-bot-face/g)?.length ?? 0)
      assert.deepEqual([shown(before), shown(after)], [[1, 0], [0, 1]])
      assert.deepEqual(botsOnNode([bot('e', { link: link({ kind: 'roadmap', roadmap: 'launch' }) })], { kind: 'epic', epicSlug: EPIC, slug: EPIC }).map(({ id }) => id), ['e'])
      assert.doesNotMatch(sourceOf('planning/graphSync.ts') + sourceOf('planning/PlanningGraph.tsx'), /[bB]ots/)
    }]
  ]
}
