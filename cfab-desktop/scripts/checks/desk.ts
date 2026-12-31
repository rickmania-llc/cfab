import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, utimesSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { liveOf } from '../../src/main/sessions/held/following'
import { countOf } from '../../src/main/sessions/indexProgress'
import { getKnowledgeChanges } from '../../src/main/store/loaders/knowledge'
import { getFeature, getPlan, getRD } from '../../src/main/store/loaders/planning'
import { BAR_WORDS, LEAVE_WORDS } from '../../src/shared/bots/botText'
import {
  NOTHING_YET, deskChoiceFrom, deskLayout, deskTabs, fileRows, filesHeading, firstTab, indexParts, knowledgeDocument, plannerDocument,
  sideWidth, stripOf, tabShown, whyNoFiles, type FeatureDocuments, type ShownDocument
} from '../../src/shared/bots/desk'
import { stepOf } from '../../src/shared/bots/steps'
import type { BotJob, BotLink, SessionInfo } from '../../src/shared/ipc'
import type { Feature } from '../../src/shared/types/planning'
import type { ThrowawayAccount } from '../throwawayAccount'
import { aBot, aBotsRun, DESKTOP_ROOT, HOUR, MINUTE, stamp, T0 } from './fixtures'
import type { Definition } from './runner'
import { putFile } from './startLab'

/** Parts of the renderer that need no page. They are typed here because their files belong to the renderer's own project. */
const load = createRequire(import.meta.url)
const { viewRun } = load('../../src/renderer/factory/runConnection') as { viewRun: (id: string) => () => void }
const { useFactoryStore } = load('../../src/renderer/factory/factoryStore') as {
  useFactoryStore: { getState: () => { runs: Record<string, { ws_connected: boolean } | undefined> } }
}
const { dragSashHandlers } = load('../../src/renderer/workbench/dragSash') as {
  dragSashHandlers: (options: { size: number; minSize: number; maxSize: number; onResize: (size: number) => void; onEnd: (size: number) => void }) => { onPointerDown: (event: unknown) => void }
}
const { goElsewhere, openInWorkbench } = load('../../src/renderer/workbench/elsewhere') as {
  goElsewhere: () => { entity: (ref: unknown) => void; file: (file: unknown) => void } | null
  openInWorkbench: () => void
}

const EPIC = 'store-ops'
const SLUG = 'stock-alerts'
const onFeature: BotLink = { kind: 'feature', epic: EPIC, feature: SLUG, title: 'Stock Alerts', here: true, inBranch: true, epicTitle: 'Store Ops' }
const onProject: BotLink = { kind: 'project', project: 'storefront', title: 'storefront', here: true, inBranch: true, epicTitle: 'Store Ops' }
const planner = (over: Partial<SessionInfo> = {}): SessionInfo => aBot({ link: onFeature, look: 'working', ...over })
const withJob = (job: BotJob | null, over: Partial<SessionInfo> = {}): SessionInfo => aBot({ job, agentType: job === 'index' ? 'knowledge' : job === 'review' ? 'factory' : job ?? 'planner', ...over })
const said = (shown: ShownDocument | null): unknown => shown && [shown.kind, shown.slug, shown.heading]
const choice = (width: number | null, isHidden = false): { width: number | null; isHidden: boolean } => ({ width, isHidden })
const sourceOf = (path: string): string => readFileSync(join(DESKTOP_ROOT, 'src/renderer', path), 'utf8')

/** A store with one feature, whose documents are written at the times the check says. */
class DocumentLab {
  readonly store: string
  private readonly names: { rds: string[]; plans: string[] } = { rds: [], plans: [] }

  constructor(account: ThrowawayAccount) {
    this.store = mkdtempSync(join(account.root, 'desk-'))
    this.write('frd', T0)
  }

  write(kind: 'frd' | 'rd' | 'plan', at: number): void {
    const folder = join(this.store, `planning/epics/${EPIC}/features/${SLUG}`)
    const path = join(folder, kind === 'frd' ? 'frd.md' : `${kind}s/1-${kind}.md`)
    putFile(path, `# The ${kind} of ${stamp(at)}\n`)
    utimesSync(path, at / 1000, at / 1000)
    if (kind !== 'frd') this.names[`${kind}s`] = [`1-${kind}`]
    const entries = (names: string[]): unknown[] => names.map((slug) => ({ slug, name: slug, status: 'complete' }))
    putFile(join(folder, 'feature.json'), JSON.stringify({ slug: SLUG, name: 'Stock Alerts', status: 'defined', rds: entries(this.names.rds), plans: entries(this.names.plans), factory_runs: [] }))
  }

  async documents(): Promise<FeatureDocuments> {
    const feature = await getFeature(this.store, EPIC, SLUG)
    const [rd, plan] = [await getRD(this.store, EPIC, SLUG, '1-rd'), await getPlan(this.store, EPIC, SLUG, '1-plan')]
    const of = (slug: string, read: { exists: boolean; mtime?: number } | null) => (read?.exists ? { slug, at: read.mtime ?? null } : null)
    return { frd: feature?.frd_content ? { slug: SLUG, at: feature.frd_at ?? null } : null, rd: of('1-rd', rd), plan: of('1-plan', plan) }
  }
}

const FRD = { slug: SLUG, at: T0 }
const RD = { slug: '1-rd', at: T0 }
const PLAN = { slug: '1-plan', at: T0 }
const aFeature = (over: Partial<Feature> = {}): Feature =>
  ({ frd_content: '# FRD', rds: [], plans: [], factory_runs: [], status: 'defined', ...over }) as unknown as Feature

/** A sash and a pointer, without a page. */
function dragged(steps: number[], options: { size: number; minSize: number; maxSize: number }): { guides: number[]; given: number[]; givenWhileDown: number } {
  const listeners = new Map<string, (event: { clientX: number }) => void>()
  const element = {
    setPointerCapture: () => {}, hasPointerCapture: () => false, releasePointerCapture: () => {},
    addEventListener: (name: string, listener: (event: { clientX: number }) => void) => listeners.set(name, listener),
    removeEventListener: (name: string) => listeners.delete(name)
  }
  const before = Object.getOwnPropertyDescriptor(globalThis, 'document')
  Object.defineProperty(globalThis, 'document', { configurable: true, value: { body: { style: { userSelect: '' } } } })
  const [guides, given]: [number[], number[]] = [[], []]
  try {
    const { onPointerDown } = dragSashHandlers({ ...options, onResize: (size) => guides.push(size), onEnd: (size) => given.push(size) })
    onPointerDown({ button: 0, currentTarget: element, pointerId: 1, clientX: 0, preventDefault: () => {} })
    for (const clientX of steps) listeners.get('pointermove')?.({ clientX })
    const givenWhileDown = given.length
    listeners.get('pointerup')?.({ clientX: steps.at(-1) ?? 0 })
    listeners.get('lostpointercapture')?.({ clientX: 0 })
    return { guides, given, givenWhileDown }
  } finally {
    if (before) Object.defineProperty(globalThis, 'document', before)
    else Reflect.deleteProperty(globalThis, 'document')
  }
}

async function withWindow(cfab: unknown, check: () => Promise<void>): Promise<void> {
  const before = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { cfab } })
  try {
    await check()
  } finally {
    if (before) Object.defineProperty(globalThis, 'window', before)
    else Reflect.deleteProperty(globalThis, 'window')
  }
}

const settled = (): Promise<void> => new Promise((resolve) => setImmediate(resolve))

export function deskChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R14-T1] each job has its first tab', () => {
      const jobs: BotJob[] = ['planner', 'factory', 'review', 'knowledge', 'index']
      assert.deepEqual(jobs.map((job) => firstTab(withJob(job))), ['document', 'run', 'tests', 'document', 'progress'])
    }],
    ['[R11-T22] the desk of a review of a project begins with its document', () => {
      assert.equal(firstTab(withJob('review', { link: onProject })), 'document')
    }],
    ['[R11-T23] the desk of a review of a feature stays', () => {
      assert.deepEqual([firstTab(withJob('review', { link: onFeature })), firstTab(withJob('review'))], ['tests', 'tests'])
    }],
    ['[R14-T2] a bot without a job and a shell have no side', () => {
      const shell = aBot({ job: null, agentType: 'shell' })
      for (const bot of [withJob(null), shell]) assert.deepEqual([firstTab(bot), deskTabs(bot, true)], [null, []])
    }],
    ['[R14-T3] a job without its work has a side that breaks nothing', () => {
      const tabs = [withJob('planner'), withJob('factory'), withJob('knowledge')].map((bot) => deskTabs(bot, false)[0])
      assert.deepEqual(tabs, ['document', 'run', 'document'])
      for (const tab of tabs) assert.match(NOTHING_YET[tab], /yet\.$/)
      assert.deepEqual([plannerDocument(withJob('planner'), { frd: null, rd: null, plan: null }), knowledgeDocument(withJob('knowledge'), [])], [null, null])
      assert.deepEqual(indexParts(undefined), { bar: null, counts: [], finished: [], failure: null })
    }],
    ['[R14-T4] the other tabs fit the bot', () => {
      const lists = [
        deskTabs(planner(), true), deskTabs(planner(), false), deskTabs(withJob('factory', { link: onFeature }), true), deskTabs(withJob('knowledge', { link: onProject }), false)
      ]
      for (const tabs of lists) assert.ok(tabs.includes('files') && tabs.includes('earlier'))
      assert.deepEqual(lists.map((tabs) => tabs.includes('tests')), [true, false, true, false])
    }],
    ['[R14-T5] before the RD is stored the FRD is shown under what it writes', async () => {
      const documents = await new DocumentLab(account).documents()
      assert.deepEqual(said(plannerDocument(planner({ step: 'rd' }), documents)), ['frd', SLUG, 'Writing the RD'])
    }],
    ['[R14-T6] the RD is shown when it is stored', async () => {
      const lab = new DocumentLab(account)
      const bot = planner({ step: 'rd', makingSince: T0 + MINUTE })
      assert.deepEqual(said(plannerDocument(bot, await lab.documents())), ['frd', SLUG, 'Writing the RD'])
      lab.write('rd', T0 + 5 * MINUTE)
      assert.deepEqual(said(plannerDocument(bot, await lab.documents())), ['rd', '1-rd', null])
    }],
    ['[R14-T7] before the plan is stored the RD is shown under what it writes', () => {
      const bot = planner({ step: 'plan' })
      assert.deepEqual(said(plannerDocument(bot, { frd: FRD, rd: RD, plan: null })), ['rd', '1-rd', 'Writing the plan'])
      assert.deepEqual(said(plannerDocument(bot, { frd: FRD, rd: RD, plan: PLAN })), ['plan', '1-plan', null])
    }],
    ['[R14-T8] an RD that is written again stays until its change comes', async () => {
      const lab = new DocumentLab(account)
      lab.write('rd', T0)
      const { making, makingSince } = liveOf({ t: 'live', agents: [{ id: 'a1', type: 'cfab:rd-writer', since: stamp(T0 + MINUTE) }] })
      const bot = planner({ step: stepOf('planner', making), makingSince })
      assert.deepEqual(said(plannerDocument(bot, await lab.documents())), ['rd', '1-rd', 'Writing the RD'])
      lab.write('rd', T0 + 5 * MINUTE)
      assert.deepEqual(said(plannerDocument(bot, await lab.documents())), ['rd', '1-rd', null])
    }],
    ['[R14-T9] a helper agent of another kind does not take the heading away', () => {
      const { making, makingSince } = liveOf({ t: 'live', agents: [
        { id: 'a1', type: 'rd-writer', since: stamp(T0 + MINUTE) }, { id: 'a2', type: 'Explore', since: stamp(T0 + 2 * MINUTE) }
      ] })
      assert.equal(makingSince, T0 + MINUTE)
      const bot = planner({ step: stepOf('planner', making), makingSince })
      assert.deepEqual(said(plannerDocument(bot, { frd: FRD, rd: null, plan: null })), ['frd', SLUG, 'Writing the RD'])
    }],
    ['[R14-T10] after the work the last written document is shown', () => {
      const bot = planner({ look: 'resting', link: { ...onFeature, did: ['create-rd', 'create-plan'] } })
      assert.deepEqual(said(plannerDocument(bot, { frd: FRD, rd: RD, plan: PLAN })), ['plan', '1-plan', null])
      const refined = planner({ look: 'resting', link: { ...onFeature, did: ['create-plan', 'refine-rd'] } })
      assert.deepEqual(said(plannerDocument(refined, { frd: FRD, rd: RD, plan: PLAN })), ['rd', '1-rd', null])
    }],
    ['[R14-T11] a planner on a roadmap or an epic gets that page\'s text', () => {
      const none = { frd: null, rd: null, plan: null }
      const roadmap: BotLink = { kind: 'roadmap', epic: EPIC, roadmap: 'launch', title: 'Launch', here: true, inBranch: true, epicTitle: 'Store Ops' }
      const epic: BotLink = { kind: 'epic', epic: EPIC, title: 'Store Ops', here: true, inBranch: true, epicTitle: 'Store Ops' }
      assert.deepEqual([roadmap, epic].map((link) => said(plannerDocument(planner({ link }), none))), [['roadmap', 'launch', null], ['epic', EPIC, null]])
    }],
    ['[R14-T12] a knowledge bot gets what it changed last', async () => {
      const store = mkdtempSync(join(account.root, 'desk-'))
      const at = (path: string, time: number): void => {
        putFile(join(store, path), '# Text\n')
        utimesSync(join(store, path), time / 1000, time / 1000)
      }
      putFile(join(store, 'knowledge/index.json'), JSON.stringify({ projects: [{ id: 'storefront', path: '/w/storefront' }] }))
      putFile(join(store, 'knowledge/projects/storefront/index.json'), JSON.stringify({ id: 'storefront', systems: [{ slug: 'checkout', name: 'Checkout', description: '', entry_points: [] }] }))
      putFile(join(store, 'knowledge/integrations/index.json'), JSON.stringify({ integrations: [{ id: 'payments', name: 'Payments', projects: ['storefront'] }, { id: 'mail', name: 'Mail', projects: ['other'] }] }))
      at('knowledge/projects/storefront/systems/checkout.md', T0 + MINUTE)
      at('knowledge/integrations/payments.md', T0 + 2 * MINUTE)
      at('knowledge/integrations/mail.md', T0 + HOUR)
      const changed = await getKnowledgeChanges(store, 'storefront')
      const bot = (did: string[]): SessionInfo => withJob('knowledge', { link: { ...onProject, did } })
      assert.deepEqual(said(knowledgeDocument(bot(['system create', 'integration add']), changed)), ['integration', 'payments', null])
      assert.deepEqual(said(knowledgeDocument(bot([]), changed)), ['overview', 'storefront', null])
    }],
    ['[R14-T13] the tab follows a change of the job', () => {
      const chosen = { job: 'planner' as const, tab: 'document' as const }
      assert.equal(tabShown(deskTabs(planner(), true), chosen, 'planner'), 'document')
      const factory = withJob('factory', { link: onFeature, run: aBotsRun() })
      assert.equal(tabShown(deskTabs(factory, true), chosen, 'factory'), 'run')
      assert.equal(tabShown(deskTabs(factory, true), { job: 'planner', tab: 'files' }, 'factory'), 'run')
    }],
    ['[R14-T14] the strip shows each step as done, current or still to come', () => {
      const complete = [{ slug: 'x', name: 'x', status: 'complete' }] as unknown as Feature['rds']
      const steps = stripOf(planner({ step: 'plan' }), aFeature({ rds: complete }))
      assert.deepEqual(steps?.map(({ name, state, hasFace }) => [name, state, hasFace]), [
        ['FRD', 'done', false], ['RD', 'done', false], ['Plan', 'current', true], ['Factory', 'to-come', false], ['Review', 'to-come', false]
      ])
    }],
    ['[R14-T15] the strip is there for a feature and its run only', () => {
      const run = withJob('factory', { link: { ...onFeature, runId: 'r1' }, step: 'factory' })
      const others: Partial<SessionInfo>[] = [{ link: { kind: 'epic', epic: EPIC, title: 'Store Ops', here: true, inBranch: true, epicTitle: 'Store Ops' } }, { link: onProject }, { link: undefined }]
      assert.deepEqual([run, ...others.map((over) => planner(over))].map((bot) => stripOf(bot, aFeature()) !== null), [true, false, false, false])
    }],
    ['[R14-T16] the side takes 46 of 100 at first', () => {
      assert.equal(deskLayout(1200, choice(null)).side, 552)
    }],
    ['[R14-T17] neither part gets below its least width', () => {
      assert.deepEqual([sideWidth(1000, 100), sideWidth(1000, 900)], [320, 520])
    }],
    ['[R14-T18] a remembered width that no longer fits is made smaller', () => {
      assert.deepEqual(deskLayout(900, choice(700)), { fits: true, side: 420, terminal: 480 })
    }],
    ['[R14-T19] below 800 px for both the side is not shown', () => {
      assert.deepEqual(deskLayout(799, choice(null)), { fits: false, side: 0, terminal: 799 })
      assert.deepEqual(deskLayout(800, choice(null)), { fits: true, side: 320, terminal: 480 })
      assert.match(sourceOf('bots/OpenBotView.tsx'), /side=\{hasSide \? \{ isShown: isSideShown, onToggle: desk\.toggle \}/)
    }],
    ['[R14-T20] a remembered value that is no width is not used', () => {
      const first = deskLayout(1200, choice(null))
      for (const text of ['{"width":"abc"}', '{"width":-5}', 'abc', null]) assert.deepEqual(deskLayout(1200, deskChoiceFrom(text)), first)
      assert.deepEqual(deskChoiceFrom('{"width":400,"isHidden":true}'), choice(400, true))
    }],
    ['[R14-T21] a drag sends one size to the agent', () => {
      const steps = Array.from({ length: 30 }, (_, at) => -Math.round(((at + 1) * 200) / 30))
      const { guides, given, givenWhileDown } = dragged(steps, { size: 400, minSize: 320, maxSize: 720 })
      assert.deepEqual([guides.length, givenWhileDown, given], [30, 0, [600]])
      assert.deepEqual(dragged([], { size: 400, minSize: 320, maxSize: 720 }).given, [])
      const desk = sourceOf('bots/useDesk.ts')
      assert.match(desk, /onResize: setGuide/)
      assert.match(desk, /onEnd: \(width\) => \{[^}]*choose\(/)
    }],
    ['[R14-T22] hiding and showing the side does not make a new view of the terminal', () => {
      const view = sourceOf('bots/OpenBotView.tsx')
      assert.equal(view.match(/<TerminalView/g)?.length, 1)
      const row = view.slice(view.indexOf('className="cfab-desk"'))
      const [terminal, side] = [row.indexOf('<div className="cfab-open-bot__terminal">'), row.indexOf('isSideShown && (')]
      assert.ok(terminal > 0 && terminal < side)
      assert.match(row, /^className="cfab-desk">\s*<div className="cfab-open-bot__terminal">\s*<TerminalView key=\{viewKey\} sessionId=\{id\} isVisible \/>\s*<\/div>/)
      assert.match(view, /const viewKey = useViewKey\(id, session\)/)
    }],
    ['[R14-T23] one of two views of a run closes and the run stays connected', async () => {
      const [subscribed, left]: [string[], string[]] = [[], []]
      const cfab = {
        store: { getRun: async (id: string) => ({ run_id: id, status: 'running', phase: 'execute', requirements: [] }) },
        watch: { subscribe: async (topic: string) => { subscribed.push(topic); return 's1' }, unsubscribe: async (id: string) => { left.push(id) } },
        events: { on: () => () => {} }
      }
      await withWindow(cfab, async () => {
        const isConnected = (): boolean | undefined => useFactoryStore.getState().runs.R?.ws_connected
        const [closePage, closeDesk] = [viewRun('R'), viewRun('R')]
        await settled()
        assert.deepEqual([isConnected(), subscribed], [true, ['factory/runs/R/*']])
        closeDesk()
        closeDesk()
        await settled()
        assert.deepEqual([isConnected(), left], [true, []])
        closePage()
        await settled()
        assert.deepEqual([isConnected(), left], [false, ['s1']])
      })
    }],
    ['[R14-T24] the touched files say since when they are known', () => {
      const since = Date.parse('2026-12-26T14:02:00Z')
      assert.equal(filesHeading(since, since + 2 * HOUR, 'UTC'), 'Since it was started today at 14:02')
      assert.equal(fileRows({ since, files: [{ path: '/w/a', count: 1, at: since }, { path: '/w/b', count: 2, at: since }] }, []).length, 2)
    }],
    ['[R14-T25] an older helper cannot tell the files', () => {
      assert.equal(whyNoFiles(aBot()), 'This bot was started before CFAB could see this. Reopen it to get the list.')
      assert.equal(whyNoFiles(aBot({ isFollowed: true })), null)
    }],
    ['[R14-T26] only a file inside a known project can be opened', () => {
      const files = ['/w/storefront/a.py', '/w/storefront-old/b.py', '/etc/hosts'].map((path) => ({ path, count: 1, at: T0 }))
      const rows = fileRows({ since: T0, files }, [{ id: 'storefront', path: '/w/storefront' }, { id: 'unknown', path: '' }])
      assert.deepEqual(new Map(rows.map(({ path, open }) => [path, open])), new Map<string, unknown>([
        ['/w/storefront/a.py', { root: '/w/storefront', relPath: 'a.py', project: 'storefront' }], ['/w/storefront-old/b.py', null], ['/etc/hosts', null]
      ]))
    }],
    ['[R14-T27] the bar has its new words beside the old ones', () => {
      const { back, popOut, end } = BAR_WORDS
      const { leave, leaveTitle } = LEAVE_WORDS
      assert.deepEqual([back, popOut, end, leave], ['Back', 'Pop out', 'End', 'Leave it running'])
      assert.match(leaveTitle, /same as Back/)
      assert.match(sourceOf('bots/BotBar.tsx'), /title=\{LEAVE_WORDS\.leaveTitle\} onClick=\{onBack\}/)
    }],
    ['[R14-T28] what is opened from the Wall\'s window goes to the workbench', async () => {
      const [asked, opened]: [unknown[], unknown[]] = [[], []]
      const ref = { entityType: 'feature' as const, ref: { epic: EPIC, feature: SLUG } }
      const file = { root: '/w/storefront', relPath: 'a.py', project: 'storefront' }
      await withWindow({ windows: { showWork: async (work: unknown) => { asked.push(work) }, showFile: async (each: unknown) => { opened.push(each) } } }, async () => {
        assert.equal(goElsewhere(), null)
        openInWorkbench()
        goElsewhere()?.entity(ref)
        goElsewhere()?.file(file)
      })
      assert.deepEqual([asked, opened], [[ref], [file]])
      const source = sourceOf('workbench/openEntity.ts')
      const bodyOf = (name: string): string => source.slice(source.indexOf(`export function ${name}(`)).split('\n}\n')[0]
      for (const name of ['openEntity', 'openProjectFile', 'openSourceCitation']) assert.match(bodyOf(name), /if \(!api\) return goElsewhere\(\)\?\./, name)
      assert.match(sourceOf('command-center/CommandCenterApp.tsx'), /^openInWorkbench\(\)$/m)
    }],
    ['[R14-T29] the progress of an index has its parts', () => {
      const index = countOf({
        directories: { total: 52, documented: 34 }, files_total: 410, units: { total: 9, remaining: 4, ready: true },
        finalize: { done: false, overview_md: true, tech_stack_md: false, index_json: false }
      })
      assert.ok(index)
      const parts = indexParts({ ...index, reason: null })
      assert.deepEqual(parts, {
        bar: { value: 34, max: 52 }, finished: ['Overview'], failure: null,
        counts: [{ name: 'Folders', text: '34 of 52' }, { name: 'Units', text: '5 of 9' }, { name: 'Files', text: '410' }]
      })
      assert.equal(indexParts({ ...index, reason: 'the project is not indexed' }).failure, 'the project is not indexed')
      const uncounted = { mapped: 0, total: 0, units: { done: 0, total: 0 }, files: 0, finished: [], reason: null }
      assert.deepEqual(indexParts(uncounted), { bar: null, counts: [], finished: [], failure: null })
    }]
  ]
}
