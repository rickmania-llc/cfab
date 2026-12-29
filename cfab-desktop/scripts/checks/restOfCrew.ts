import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { CrewSince } from '../../src/main/sessions/crewSince'
import { SeenStops } from '../../src/main/sessions/seenStops'
import { getRuns } from '../../src/main/store/loaders/factory'
import { getEpic, getFeature } from '../../src/main/store/loaders/planning'
import { clientsFor, initialClientFor, offeredClients, type NonShellAgentType, type WorkflowName } from '../../src/shared/agentLaunch'
import { countsText } from '../../src/shared/bots/botText'
import { countBots, crewGroups, groupCount } from '../../src/shared/bots/crew'
import { SEND_CHOICES, canWorkOnNothing, startOn, workForJob } from '../../src/shared/bots/sendChoices'
import { pictureOf, sinceLine, type RunNow } from '../../src/shared/bots/sinceLine'
import type { WorkSources } from '../../src/shared/bots/workChoice'
import { DEFAULT_SETTINGS, type BotLink, type SessionInfo } from '../../src/shared/ipc'
import { indexLaunchArgs } from '../../src/shared/projectIndexState'
import type { ThrowawayAccount } from '../throwawayAccount'
import { HandClock } from './doubles'
import { aBot, DESKTOP_ROOT, HOUR, MINUTE, stamp, T0 } from './fixtures'
import type { Definition } from './runner'
import { putFile, withStarts } from './startLab'

const EPIC = 'store-ops'
const ZEBRA = 'zebra-4711'
const link = (feature: string, did: string[] = [], title = feature): BotLink =>
  ({ kind: 'feature', epic: EPIC, feature, title, epicTitle: 'Store Ops', here: true, inBranch: true, did })

/** A store, the app's own file and the bots, of which each app start has a new CrewSince. */
class CrewLab {
  readonly store: string
  readonly file: string
  readonly clock = new HandClock(T0)
  readonly read: string[] = []
  bots: SessionInfo[] = []
  crew!: CrewSince
  seen!: SeenStops

  constructor(account: ThrowawayAccount, text?: string) {
    this.store = mkdtempSync(join(account.root, 'crew-'))
    this.file = join(this.store, 'app/bots.json')
    if (text !== undefined) putFile(this.file, text)
    this.start()
  }

  start(): void {
    this.seen = new SeenStops({ file: this.file, now: () => this.clock.now() })
    this.seen.load()
    this.seen.noteStart()
    this.crew = new CrewSince({
      seen: this.seen, clock: this.clock, bots: async () => this.bots,
      runs: async () => (await getRuns(this.store)).runs,
      feature: async (epic, slug) => {
        this.read.push(slug)
        return getFeature(this.store, epic, slug)
      },
      epic: (slug) => getEpic(this.store, slug), onChanged: () => {}
    })
  }

  feature(slug: string, runs: Record<string, unknown>[], plans = ['plan-a']): void {
    putFile(join(this.store, `planning/epics/${EPIC}/features/${slug}/feature.json`), JSON.stringify({
      slug, name: `The ${slug}`, status: 'complete', factory_runs: runs,
      plans: plans.map((plan) => ({ slug: plan, name: plan, status: 'complete' }))
    }))
  }

  run(id: string, feature: string, over: Record<string, unknown> = {}): Record<string, unknown> {
    const completed = stamp(T0 + 5 * MINUTE)
    putFile(join(this.store, 'factory/runs', id, 'run-state.json'), JSON.stringify({
      run_id: id, status: 'completed', phase: 'done', pipeline_version: 'v2', epic_slug: EPIC, feature_slug: feature, started_at: stamp(T0 - HOUR),
      completed_at: completed, test_status: 'pass', session: { id: `bot-of-${id}` }, ...over
    }))
    return { run_id: id, plan_slug: 'plan-a', status: 'completed', pipeline_version: 'v2', completed_at: over.completed_at ?? completed, test_status: 'pass' }
  }

  /** A feature with one run that waits for a review. */
  waits(slug: string, over: Record<string, unknown> = {}): void {
    this.feature(slug, [this.run(`run-${slug}`, slug, over)])
  }

  async waiting(): Promise<string[]> {
    return (await this.crew.runsToReview()).map(({ feature }) => feature)
  }

  kept(): Record<string, unknown> {
    return JSON.parse(readFileSync(this.file, 'utf8')) as Record<string, unknown>
  }
}

const aRunNow = (id: string, status: RunNow['status'], over: Partial<RunNow> = {}): RunNow =>
  ({ run_id: id, status, testing_pause: null, started_at: stamp(T0 + MINUTE), completed_at: stamp(T0 + HOUR), epic_slug: EPIC, feature_slug: id, ...over })
const slugOf = (run: RunNow): string => run.feature_slug ?? run.run_id
const stopped = (id: string): SessionInfo => aBot({ id, name: `${id}-bot`, look: 'stopped', need: 'stopped-unexpectedly', since: T0 + MINUTE })

const STORE: WorkSources = {
  epics: [{ slug: EPIC, name: 'Store Ops', features: [
    { slug: 'a', name: 'A', status: 'planning' }, { slug: 'b', name: 'B', status: 'executed' }, { slug: 'c', name: 'C', status: 'defined' }
  ] }],
  roadmaps: [{ epic: EPIC, slug: 'launch', name: 'Launch' }],
  projects: [{ id: 'storefront', name: 'storefront' }]
}

export function restOfCrewChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R13-T1] a run that finished after the first start waits for a review in Crew', async () => {
      const lab = new CrewLab(account)
      lab.waits('stock-alerts')
      assert.deepEqual(await lab.crew.runsToReview(), [
        { epic: EPIC, feature: 'stock-alerts', name: 'The stock-alerts', runId: 'run-stock-alerts', testStatus: 'pass', bot: 'bot-of-run-stock-alerts' }
      ])
    }],
    ['[R13-T2] runs from before the first start are not shown', async () => {
      const lab = new CrewLab(account)
      for (let at = 0; at < 40; at += 1) lab.waits(`f${at}`, { completed_at: stamp(T0 - MINUTE) })
      assert.deepEqual(await lab.waiting(), [])
      assert.deepEqual(lab.read, [])
    }],
    ['[R13-T3] the time of the first start is written once', async () => {
      const lab = new CrewLab(account)
      lab.waits('stock-alerts', { completed_at: stamp(T0 + HOUR) })
      await lab.clock.advance(2 * HOUR)
      lab.start()
      assert.deepEqual(await lab.waiting(), ['stock-alerts'])
    }],
    ['[R13-T4] an entry goes when it is dismissed or signed', async () => {
      const lab = new CrewLab(account)
      for (const slug of ['one', 'two']) lab.waits(slug)
      assert.deepEqual((await lab.waiting()).sort(), ['one', 'two'])
      await lab.crew.dismissRun('run-one')
      lab.feature('two', [{ ...lab.run('run-two', 'two'), sign_off: { outcome: 'approved', signed_at: stamp(T0 + HOUR) } }])
      lab.crew.storeChanged()
      assert.deepEqual(await lab.waiting(), [])
      lab.start()
      assert.deepEqual(await lab.waiting(), [])
    }],
    ['[R13-T5] two runs of one feature are one entry', async () => {
      const lab = new CrewLab(account)
      lab.feature('one', [lab.run('r1', 'one'), { ...lab.run('r2', 'one'), plan_slug: 'plan-b' }], ['plan-a', 'plan-b'])
      assert.deepEqual(await lab.waiting(), ['one'])
    }],
    ['[R13-T6] only a feature whose next step is the review is shown', async () => {
      const lab = new CrewLab(account)
      lab.feature('one', [lab.run('r1', 'one')], ['plan-a', 'plan-b'])
      lab.run('r2', 'one', { status: 'running', completed_at: undefined })
      assert.deepEqual(await lab.waiting(), [])
    }],
    ['[R13-T7] the number beside Needs you counts them and no other number does', () => {
      const bots = ['1', '2'].map((id) => aBot({ id, look: 'waiting', need: 'stopped-turn' }))
      const [group] = crewGroups(bots, 3)
      assert.deepEqual([group.key, groupCount(group, 3), countBots(bots).needYou], ['needs-you', 5, 2])
      assert.match(countsText(countBots(bots)), /2 need you/)
      assert.deepEqual(crewGroups([], 1).map(({ key }) => key), ['needs-you'])
      for (const file of ['workbench/StatusBar.tsx', 'workbench/RightRail.tsx']) {
        assert.doesNotMatch(readFileSync(join(DESKTOP_ROOT, 'src/renderer', file), 'utf8'), /[rR]unsToReview/)
      }
    }],
    ['[R13-T8] only features with a newer run are read', async () => {
      const lab = new CrewLab(account)
      for (let at = 0; at < 500; at += 1) lab.waits(`f${at}`, at < 2 ? {} : { completed_at: stamp(T0 - MINUTE) })
      assert.deepEqual((await lab.waiting()).sort(), ['f0', 'f1'])
      await lab.crew.runsToReview()
      assert.deepEqual([...lab.read].sort(), ['f0', 'f1'])
    }],
    ['[R13-T9] the line since the last visit names what happened', () => {
      const picture = pictureOf([aBot({ link: link('cart-sync') })], [aRunNow('stock-alerts', 'running')], T0)
      const bots = [aBot({ link: link('cart-sync', ['create-rd'], 'Cart sync') }), stopped('factory')]
      assert.equal(sinceLine(picture, bots, [aRunNow('stock-alerts', 'completed')], () => 'Stock Alerts'),
        'factory-bot stopped unexpectedly, the run of Stock Alerts finished, and the RD for Cart sync was written')
    }],
    ['a run that ended with findings is a finished run in the line', () => {
      const picture = pictureOf([], [aRunNow('stock-alerts', 'running')], T0)
      assert.equal(sinceLine(picture, [], [aRunNow('stock-alerts', 'completed_with_findings')], () => 'Stock Alerts'), 'the run of Stock Alerts finished')
    }],
    ['every change that Crew shows is told by the one event', () => {
      const sourceAt = (path: string): string => readFileSync(join(DESKTOP_ROOT, 'src', path), 'utf8')
      assert.doesNotMatch(['shared/ipc.ts', 'main/index.ts', 'main/ipc/sessionHandlers.ts', 'renderer/bots/crewData.ts'].map(sourceAt).join('\n'), /crew:changed/)
      assert.match(sourceAt('main/index.ts'), /new CrewSince\(\{[\s\S]*?onChanged: broadcastSessionsChanged\n\}\)/)
    }],
    ['[R13-T10] of seven things three are named and four are counted', () => {
      const line = sinceLine(pictureOf([], [], T0), [], Array.from({ length: 7 }, (_, at) => aRunNow(`f${at}`, 'running')), slugOf) ?? ''
      assert.ok(line.endsWith('and 4 more'), line)
      assert.equal(line.match(/went into the factory/g)?.length, 3)
    }],
    ['[R13-T11] nothing new gives no line', () => {
      const bots = [aBot({ link: link('cart-sync', ['create-rd']) })]
      const runs = [aRunNow('r1', 'completed'), aRunNow('r2', 'running')]
      assert.equal(sinceLine(pictureOf(bots, runs, T0), bots, runs, slugOf), null)
    }],
    ['[R13-T12] the first start takes the picture and shows no line', async () => {
      const lab = new CrewLab(account)
      lab.bots = [aBot({ id: 'one', link: link('cart-sync', ['create-rd']) })]
      assert.equal(await lab.crew.sinceLast(), null)
      assert.deepEqual((lab.kept().crew as { did: unknown }).did, { one: ['create-rd cart-sync'] })
    }],
    ['[R13-T13] a bot that is gone or new does not break the line', () => {
      const picture = pictureOf([aBot({ id: 'gone', name: 'gone-bot', link: link('cart-sync', ['create-rd']) })], [], T0)
      assert.equal(sinceLine(picture, [aBot({ id: 'new', link: link('stock-alerts', ['create-plan'], 'Stock Alerts') })], [], slugOf), 'the plan for Stock Alerts was written')
    }],
    ['[R13-T14] the picture is taken when Crew is left and when it is cleared', async () => {
      const lab = new CrewLab(account)
      await lab.crew.sinceLast()
      lab.bots = [aBot({ id: 'one', link: link('cart-sync', ['create-rd']) })]
      assert.equal(await lab.crew.sinceLast(), 'the RD for cart-sync was written')
      await lab.crew.clearSince()
      assert.equal(await lab.crew.sinceLast(), null)
      const source = readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/crewData.ts'), 'utf8')
      assert.match(source, /leaving = setTimeout\(takePicture, 0\)/)
      assert.match(source, /setLine\(null\)\n {4}takePicture\(\)/)
    }],
    ['[R13-T15] the stored picture has no words of a person or an agent', async () => {
      const lab = new CrewLab(account)
      lab.waits('stock-alerts', { test_status_reason: ZEBRA, project_name: ZEBRA })
      lab.bots = [aBot({
        id: 'one', name: ZEBRA, lastActivity: ZEBRA, doing: ZEBRA, link: link('cart-sync', ['create-rd'], ZEBRA), helpers: [{ id: 'h', title: ZEBRA, since: T0 }],
        requests: [{ id: 'p', kind: 'permission', text: ZEBRA, about: 'command', questions: [], ofHelper: false, since: T0, canAnswer: true, why: null }]
      })]
      await lab.crew.clearSince()
      assert.ok(!readFileSync(lab.file, 'utf8').includes(ZEBRA))
      assert.deepEqual(lab.kept().crew, { at: new Date(T0).toISOString(), did: { one: ['create-rd cart-sync'] }, runs: { 'run-stock-alerts': 'completed' } })
    }],
    ['[R13-T16] what was seen and dismissed is kept beside the picture', async () => {
      const [seen, dismissed] = [{ one: stamp(T0) }, { two: stamp(T0) }]
      const lab = new CrewLab(account, JSON.stringify({ version: 1, seen, dismissed }))
      await lab.crew.clearSince()
      const first = lab.kept()
      lab.seen.see('three', stamp(T0))
      const second = lab.kept()
      assert.deepEqual([first.seen, second.seen], [seen, { ...seen, three: stamp(T0) }])
      for (const kept of [first, second]) {
        assert.deepEqual([kept.dismissed, kept.first_start], [dismissed, new Date(T0).toISOString()])
        assert.ok(kept.crew)
      }
    }],
    ['[R13-T17] a broken file of what was seen counts as empty', async () => {
      const lab = new CrewLab(account, '{')
      assert.equal(await lab.crew.sinceLast(), null)
      assert.deepEqual([lab.kept().seen, lab.kept().first_start], [{}, new Date(T0).toISOString()])
    }],
    ['[R13-T18] a job offers only the work it can do', () => {
      const built = ([['a', ['pending', 'complete'], 0], ['b', ['complete'], 1], ['c', [], 0]] as const).map(([slug, plans, count]) => ({
        epic: EPIC, feature: { slug, plans: plans.map((status) => ({ status })), factory_runs: Array.from({ length: count }, () => ({ run_id: 'r' })) }
      })) as unknown as Parameters<typeof workForJob>[2]
      const offered = (job: WorkflowName): string[] => [
        ...workForJob(job, STORE, built).map(({ title }) => title), ...(canWorkOnNothing(job) ? ['none'] : [])
      ]
      assert.deepEqual(offered('planner'), ['Store Ops', 'A', 'B', 'C', 'Launch', 'none'])
      assert.ok(offered('factory').includes('A') && !offered('factory').includes('C'))
      assert.deepEqual([offered('review'), offered('knowledge'), offered('index')], [['B'], ['storefront', 'none'], ['storefront']])
    }],
    ['[R13-T19] the index is a job that can be started', async () => {
      await withStarts(account, {}, async ({ coordinator, lab, commitArgs, terminals }) => {
        const wanted = await startOn({
          feature: async () => null, runs: async () => [], project: async () => ({ resolvedPath: lab.root, pathExists: true })
        }, 'index', { kind: 'project', project: 'storefront' })
        assert.ok('agentType' in wanted && wanted.agentType !== 'shell')
        const { launchRequestId, context } = await coordinator.prepare(1, { flowId: 'index', source: { kind: 'new', ...wanted } })
        assert.deepEqual([context.agentType, context.cwd], ['index', lab.root])
        void coordinator.commit(1, commitArgs(launchRequestId)).catch(() => {})
        await new Promise((done) => setTimeout(done, 20))
        assert.ok(terminals.at(-1)?.command.includes('/cfab-index storefront'), String(terminals.at(-1)?.command))
      })
    }],
    ["[R13-T20] the project's action sends an index bot", () => {
      const { agentType, intent } = indexLaunchArgs('storefront', null, false)
      assert.deepEqual([agentType, intent], ['index', { kind: 'workflow', workflow: 'index', taskSuffix: ' storefront' }])
    }],
    ['[R13-T21] the index is not offered to an agent without the skill', async () => {
      const settings = { ...DEFAULT_SETTINGS.agentLaunch, enabledClients: 'all', preferredClient: 'codex' } as const
      assert.deepEqual([true, false].map((hasSkill) => offeredClients(settings, clientsFor('index', hasSkill))), [['claude', 'agy'], ['claude']])
      assert.equal(initialClientFor(settings, clientsFor('index', false)), 'claude')
      assert.deepEqual(offeredClients(settings, clientsFor('planner', false)), ['claude', 'codex', 'agy'])
      await withStarts(account, { hasAgyIndexSkill: true }, async ({ coordinator, lab, commitArgs }) => {
        const { launchRequestId, availability } = await coordinator.prepare(1, { flowId: 'index', source: { kind: 'new', ...indexLaunchArgs('storefront', lab.root, true) } })
        assert.deepEqual([availability.claude.available, availability.agy.available, availability.codex.available], [true, true, false])
        const result = await coordinator.commit(1, commitArgs(launchRequestId, { client: 'codex' }))
        assert.equal(result.kind, 'preProcessFailed')
      })
    }],
    ['[R13-T22] an unknown job is still refused', async () => {
      await withStarts(account, {}, async ({ coordinator, lab, terminals }) => {
        await assert.rejects(coordinator.prepare(1, {
          flowId: 'indexer', source: { kind: 'new', agentType: 'indexer' as NonShellAgentType, cwd: lab.root, intent: { kind: 'none' } }
        }), /non-shell role/)
        assert.equal(terminals.length, 0)
      })
    }],
    ['[R13-T23] the dialog lists the five jobs and the plain shell', () => {
      assert.deepEqual(SEND_CHOICES.map(({ agentType }) => agentType), ['planner', 'factory', 'review', 'knowledge', 'index', 'shell'])
      assert.deepEqual(SEND_CHOICES.map(({ name }) => name), ['Planner', 'Factory', 'Review', 'Knowledge', 'Index', 'Plain shell'])
    }],
    ['[R13-T24] a feature that cannot be read is left out of the runs to review', async () => {
      const lab = new CrewLab(account)
      for (const slug of ['one', 'two', 'three']) lab.waits(slug)
      writeFileSync(join(lab.store, `planning/epics/${EPIC}/features/two/feature.json`), '{')
      assert.deepEqual((await lab.waiting()).sort(), ['one', 'three'])
      rmSync(lab.store, { recursive: true, force: true })
    }]
  ]
}
