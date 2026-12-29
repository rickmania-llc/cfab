import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { StoreReader } from '../../src/main/store/StoreReader'
import { getFeature } from '../../src/main/store/loaders/planning'
import { renderInitialPrompt } from '../../src/shared/agentLaunch'
import {
  handOverBox, nextStep, requestOf, secondBot, stepButton, stepTitle, whoHandsOver, type KnownRun, type NextStep, type StepFacts
} from '../../src/shared/bots/nextStep'
import type { BotLink, SessionInfo } from '../../src/shared/ipc'
import type { FactoryRunRef, Feature, HandOff } from '../../src/shared/types/planning'
import type { ThrowawayAccount } from '../throwawayAccount'
import { aBot, HOUR, T0 } from './fixtures'
import type { Definition } from './runner'

const SIGNED = '2026-12-20T10:00:00Z'
const OPEN = { signed_at: SIGNED, state: 'open', handled_at: null, by: null, note: null } as const
const WORK = { epic: 'store-ops', feature: 'stock-alerts' }
const FOLDER = '/s/planning/epics/store-ops/features/stock-alerts'

async function loaded(account: ThrowawayAccount, runs: unknown[]): Promise<Feature | null> {
  const store = mkdtempSync(join(account.root, 'store-'))
  const folder = join(store, 'planning/epics/store-ops/features/stock-alerts')
  mkdirSync(folder, { recursive: true })
  writeFileSync(join(folder, 'feature.json'), JSON.stringify({ slug: 'stock-alerts', name: 'Stock Alerts', status: 'complete', factory_runs: runs }))
  try {
    return await getFeature(store, 'store-ops', 'stock-alerts')
  } finally {
    rmSync(store, { recursive: true, force: true })
  }
}

const plan = (slug = 'plan-a', over: Partial<Feature['plans'][number]> = {}): Feature['plans'][number] =>
  ({ slug, name: slug, rd_slug: '1-rd', status: 'complete', path: '', stories: 3, executed: false, ...over })
const rd = (status = 'complete'): Feature['rds'][number] => ({ slug: '1-rd', name: 'RD', scope: '', layer: '', status, path: '' })
const run = (over: Partial<FactoryRunRef> = {}): FactoryRunRef => ({
  run_id: 'r1', plan_slug: 'plan-a', status: 'completed', pipeline_version: 'v2', completed_at: '2026-12-20T09:00:00Z',
  qc_report_path: '', triage_report_path: '', manual_test_suite_path: '', manual_test_count: 0, ...over
})
const signed = (outcome = 'approved', at = SIGNED): Pick<FactoryRunRef, 'sign_off'> => ({ sign_off: { outcome, signed_at: at } as FactoryRunRef['sign_off'] })
const mark = (state: HandOff['state'], at = SIGNED): Pick<FactoryRunRef, 'hand_off'> => ({ hand_off: { ...OPEN, state, signed_at: at } })
const known = (id: string, over: Partial<KnownRun> = {}): KnownRun => ({ run_id: id, status: 'completed', epic_slug: 'store-ops', feature_slug: 'stock-alerts', ...over })

export function facts(feature: Partial<Feature> = {}, runs: KnownRun[] = [known('r1')]): StepFacts & { feature: Feature } {
  return {
    epic: 'store-ops', runs,
    feature: {
      slug: 'stock-alerts', name: 'Stock Alerts', status: 'complete', type: 'standard', frd_content: '# Stock Alerts', quest_refs: [], related_projects: [],
      related_systems: [], related_integrations: [], rds: [rd()], plans: [plan()], factory_runs: [], folder: FOLDER, ...feature
    }
  }
}

const RUNS = ['none', 'pending', 'running', 'paused', 'completed', 'failed', 'cancelled']
const SIGNS = ['none', 'approved', 'changes-requested']
const MARKS = ['none', 'open', 'handled']

/** FRD, RD, plan, run, sign-off, mark, folder; a star stands for each value. */
const TABLE: [string, string][] = [
  ['* * * pending|running|paused * * *', 'nothing'],
  ['* * * completed|failed|cancelled * open *', 'follow-up'],
  ['* * yes completed none none|handled there', 'review'],
  ['* * yes completed none none|handled gone', 'blocked review'],
  ['* * yes completed approved|changes-requested none|handled *', 'nothing'],
  ['* * yes failed|cancelled * none|handled *', 'factory'],
  ['* * yes none * * *', 'factory'],
  ['no * no completed|failed|cancelled * none|handled *', 'nothing'],
  ['no * no none * * *', 'nothing'],
  ['yes no no completed|failed|cancelled * none|handled *', 'write rd'],
  ['yes no no none * * *', 'write rd'],
  ['yes yes no completed|failed|cancelled * none|handled *', 'write plan'],
  ['yes yes no none * * *', 'write plan']
]

function nameOf(step: NextStep | null): string {
  if (!step) return 'nothing'
  if (step.job === 'review') return step.blocked ? 'blocked review' : 'review'
  return step.job === 'factory' ? 'factory' : step.why === 'write' ? `write ${step.missing}` : step.why
}

export function factsOfRow([frd, hasRd, hasPlan, state, sign, marked, folder]: string[]): StepFacts {
  const status = state === 'paused' ? 'running' : state
  const entry = run({ status, ...(sign === 'none' ? {} : signed(sign)), ...(marked === 'none' ? {} : mark(marked as HandOff['state'])) })
  return facts({
    frd_content: frd === 'yes' ? 'Text' : ' \n', rds: hasRd === 'yes' ? [rd()] : [], plans: hasPlan === 'yes' ? [plan()] : [],
    factory_runs: state === 'none' ? [] : [entry]
  }, folder === 'there' && state !== 'none' ? [known('r1', { status: status as KnownRun['status'] })] : [])
}

export function allRows(): string[][] {
  const yesNo = ['yes', 'no']
  return [yesNo, yesNo, yesNo, RUNS, SIGNS, MARKS, ['there', 'gone']]
    .reduce<string[][]>((rows, values) => rows.flatMap((row) => values.map((value) => [...row, value])), [[]])
}

const ON: BotLink = { kind: 'feature', ...WORK, title: 'Stock Alerts', epicTitle: null, here: true, inBranch: true }
const on = (id: string, over: Partial<SessionInfo> = {}): SessionInfo => aBot({ id, link: ON, ...over })
const FACTORY: NextStep = { job: 'factory', plan: 'plan-a' }
const REVIEW: NextStep = { job: 'review', runId: 'r1', blocked: null }
const FOLLOW_UP: NextStep = { job: 'planner', why: 'follow-up', runId: 'r1', path: `${FOLDER}/factory-runs/r1/backlog-handoff.md` }
const WRITE_RD: NextStep = { job: 'planner', why: 'write', missing: 'rd' }
const WRITE_PLAN: NextStep = { job: 'planner', why: 'write', missing: 'plan' }

interface RoadmapStore {
  created: string
  absorbed: { run_id: string; signed_at: string }[]
  links: boolean
  isBroken: boolean
  text: string | null
  calls: number
}

/** A store with one signed run from before the marks, and a roadmap that the made-up CLI tells about. */
function oldStore(account: ThrowawayAccount, over: Partial<RoadmapStore> = {}): { reader: StoreReader; roadmap: RoadmapStore; step: () => Promise<NextStep | null>; feature: () => Promise<Feature | null> } {
  const roadmap: RoadmapStore = { created: '2026-12-01T00:00:00Z', absorbed: [], links: true, isBroken: false, text: '- Tell the shop too', calls: 0, ...over }
  const store = mkdtempSync(join(account.root, 'store-'))
  const folder = join(store, 'planning/epics/store-ops/features/stock-alerts')
  mkdirSync(join(folder, 'factory-runs/r1/backlog-handoff.md', roadmap.text === null ? '.' : '..'), { recursive: true })
  if (roadmap.text !== null) writeFileSync(join(folder, 'factory-runs/r1/backlog-handoff.md'), roadmap.text)
  writeFileSync(join(folder, 'feature.json'), JSON.stringify({
    slug: 'stock-alerts', name: 'Stock Alerts', status: 'executed', plans: [plan('plan-a', { executed: true })], factory_runs: [run(signed())]
  }))
  const answer = (data: unknown) => async () => { roadmap.calls += 1; return { ok: true as const, verb: 'v', data: typeof data === 'function' ? data() : data } }
  const reader = new StoreReader({
    getCfabDir: async () => store,
    roadmapViewSource: {
      listRoadmaps: answer(() => [roadmap.isBroken
        ? { epic: 'store-ops', slug: 'launch', valid: false, problems: [] }
        : { epic: 'store-ops', slug: 'launch', name: 'Launch', status: 'active', created_at: roadmap.created, valid: true, counts: {}, documents: 0 }]),
      showRoadmap: answer(null),
      showRoadmapLog: answer(() => ({ total: 1, entries: [{ seq: 1, summary: 's', absorbed: roadmap.absorbed }] })),
      showFeature: answer(() => ({ roadmap_items: roadmap.links ? [{ roadmap: 'launch', item: 'A1' }] : [], roadmap_issues: [] }))
    } as never
  })
  const feature = (): Promise<Feature | null> => reader.getFeature('store-ops', 'stock-alerts')
  return { reader, roadmap, feature, step: async () => { const read = await feature(); return read && nextStep({ epic: 'store-ops', feature: read, runs: [] }) } }
}

export function nextStepChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R1-T29] the loader keeps the mark of a follow-up as the CLI wrote it', async () => {
      const feature = await loaded(account, [{ run_id: 'r1', plan_slug: '1-x-plan', sign_off: { outcome: 'approved', signed_at: SIGNED }, hand_off: OPEN }])
      assert.deepEqual(feature?.factory_runs[0].hand_off, OPEN)
    }],
    ['[R1-T30] a mark of the wrong shape leaves the run without one, and the feature whole', async () => {
      const feature = await loaded(account, [{ run_id: 'r1', hand_off: 'open' }, { run_id: 'r2', hand_off: { ...OPEN, state: 'odd' } }, { run_id: 'r3', hand_off: OPEN }])
      assert.deepEqual(feature?.factory_runs.map((each) => [each.run_id, each.hand_off?.state]), [['r1', undefined], ['r2', undefined], ['r3', 'open']])
    }],
    ['[R11-T1] an FRD without an RD asks for a planner that writes the RD', () => {
      assert.deepEqual(nextStep(facts({ rds: [], plans: [] })), WRITE_RD)
      assert.deepEqual(nextStep(facts({ rds: [rd('draft')], plans: [] })), WRITE_RD)
    }],
    ['[R11-T2] an RD without a plan asks for a planner that writes the plan', () => {
      assert.deepEqual(nextStep(facts({ plans: [plan('plan-a', { status: 'draft' })] })), WRITE_PLAN)
    }],
    ['[R11-T3] a finished plan without a run asks for the factory', () => {
      assert.deepEqual(nextStep(facts()), FACTORY)
    }],
    ['[R11-T4] a finished run without a sign-off asks for a reviewer', () => {
      assert.deepEqual(nextStep(facts({ factory_runs: [run({ sign_off: null })] })), REVIEW)
    }],
    ['[R11-T5] an open follow-up asks for a planner before anything else', () => {
      assert.deepEqual(nextStep(facts({ plans: [plan(), plan('plan-b')], factory_runs: [run({ ...signed(), ...mark('open') })] })), FOLLOW_UP)
    }],
    ['[R11-T6] the expected step is right for every combination', () => {
      const fits = (row: string[], pattern: string): boolean => pattern.split(' ').every((part, at) => part === '*' || part.split('|').includes(row[at]))
      const rows = allRows()
      assert.equal(rows.length, 1008)
      for (const row of rows) {
        const found = TABLE.filter(([pattern]) => fits(row, pattern))
        assert.equal(found.length, 1, `${row.join(' ')} is in ${found.length} rows`)
        assert.equal(nameOf(nextStep(factsOfRow(row))), found[0][1], row.join(' '))
      }
    }],
    ['[R11-T7] a run that goes on gives no step', () => {
      const older = run({ run_id: 'r0', ...signed(), ...mark('open') })
      for (const status of ['pending', 'running'] as const) {
        assert.equal(nextStep(facts({ factory_runs: [older, run({ status })] }, [known('r0'), known('r1', { status })])), null)
        assert.equal(nextStep(facts({ factory_runs: [older] }, [known('r0'), known('r2', { status })])), null)
      }
    }],
    ['[R11-T8] a run found by its plan\'s path belongs to the feature', () => {
      const lost = (feature: string): KnownRun => known('r2', { status: 'running', epic_slug: null, feature_slug: null, plan_path: `/home/x/.cfab/planning/epics/store-ops/features/${feature}/plans/plan-a.md` })
      assert.equal(nextStep(facts({}, [lost('stock-alerts')])), null)
      assert.deepEqual(nextStep(facts({}, [lost('price-tags')])), FACTORY)
    }],
    ['[R11-T9] a dev FRD and an archived feature have no step', () => {
      assert.deepEqual([nextStep(facts({ type: 'dev_frd' })), nextStep(facts({ status: 'archived' }))], [null, null])
    }],
    ['[R11-T10] a feature without a text in its FRD has no step', () => {
      assert.equal(nextStep(facts({ frd_content: '', rds: [], plans: [] })), null)
    }],
    ['[R11-T11] a plan whose runs failed or were cancelled can be sent again', () => {
      assert.deepEqual(nextStep(facts({ factory_runs: [run({ status: 'failed' }), run({ run_id: 'r2', status: 'cancelled' })] })), FACTORY)
    }],
    ['[R11-T12] a review whose folder is gone is blocked with its reason', () => {
      const gone = facts({ factory_runs: [run()] }, [])
      assert.deepEqual(nextStep(gone), { ...REVIEW, blocked: "This run's folder was cleaned up; the review needs it" })
      assert.equal(stepButton(gone)?.reason, "This run's folder was cleaned up; the review needs it")
    }],
    ['[R11-T13] a run from before reviews gets no reviewer', () => {
      assert.equal(nextStep(facts({ plans: [plan('plan-a', { executed: true })], factory_runs: [run({ pipeline_version: undefined })] })), null)
    }],
    ['[R11-T14] only the latest run of a plan counts for the review', () => {
      const monday = run({ run_id: 'r1', completed_at: '2026-12-21T09:00:00Z' })
      const tuesday = run({ run_id: 'r2', completed_at: '2026-12-22T09:00:00Z', ...signed() })
      assert.equal(nextStep(facts({ factory_runs: [tuesday, monday] })), null)
    }],
    ['[R11-T15] the oldest open follow-up goes first', () => {
      const runs = ['2026-12-21T10:00:00Z', '2026-12-20T10:00:00Z'].map((at, index) => run({ run_id: `r${index}`, ...signed('approved', at), ...mark('open', at) }))
      const step = nextStep(facts({ factory_runs: runs }))
      assert.equal(step && 'runId' in step && step.runId, 'r1')
    }],
    ['[R11-T16] a run with changes requested whose follow-up is handled has no step', () => {
      const done = { plans: [plan('plan-a', { executed: true })], factory_runs: [run({ ...signed('changes-requested'), ...mark('handled') })] }
      assert.equal(nextStep(facts(done)), null)
    }],
    ['[R11-T17] of two plans the one that has not run is sent', () => {
      assert.deepEqual(nextStep(facts({ plans: [plan(), plan('plan-b')], factory_runs: [run(signed())] })), { job: 'factory', plan: 'plan-b' })
    }],
    ['[R11-T18] an old follow-up on a roadmap that was not absorbed is offered', async () => {
      const { step, feature } = oldStore(account)
      const found = await step()
      assert.equal(nameOf(found), 'follow-up')
      assert.deepEqual((await feature())?.factory_runs[0].follow_up, { roadmap: 'launch' })
    }],
    ['[R11-T19] other old follow-ups are not offered', async () => {
      const others: Record<string, Partial<RoadmapStore>> = {
        absorbed: { absorbed: [{ run_id: 'r1', signed_at: SIGNED }] }, 'signed before the roadmap': { created: '2026-12-24T00:00:00Z' },
        'on no roadmap': { links: false }, 'without a follow-up': { text: '(none)\n' }
      }
      for (const [name, over] of Object.entries(others)) assert.equal(await oldStore(account, over).step(), null, name)
    }],
    ['[R11-T20] a change of the roadmap reads the feature again', async () => {
      const { reader, roadmap, step } = oldStore(account)
      assert.equal(nameOf(await step()), 'follow-up')
      const { calls } = roadmap
      await step()
      assert.equal(roadmap.calls, calls)
      roadmap.absorbed = [{ run_id: 'r1', signed_at: SIGNED }]
      reader.invalidate('planning/store-ops/roadmaps/launch/*')
      assert.equal(await step(), null)
    }],
    ['[R11-T21] nothing is offered while the feature is still being read', () => {
      assert.equal(stepButton(undefined), null)
    }],
    ['[R11-T22] the button and the dialog have the words of the step', () => {
      const steps = { 'follow-up': facts({ factory_runs: [run({ ...signed(), ...mark('open') })] }), write: facts({ plans: [] }), review: facts({ factory_runs: [run()] }), factory: facts() }
      assert.deepEqual(Object.values(steps).map((each) => stepButton(each)?.label), ['Send a planner', 'Send a planner', 'Send a reviewer', 'Send to factory'])
      assert.deepEqual([FOLLOW_UP, WRITE_RD, WRITE_PLAN, REVIEW, FACTORY].map((step) => stepTitle(step, 'Stock Alerts')), [
        'Send a planner to Stock Alerts', 'Send a planner to Stock Alerts', 'Send a planner to Stock Alerts', 'Send a reviewer to Stock Alerts', 'Send Stock Alerts to the factory'
      ])
    }],
    ['[R11-T23] the new bot is asked for the right thing', () => {
      const requests = (over: Partial<FactoryRunRef>): (string | undefined)[] => (['claude', 'agy', 'codex'] as const)
        .map((client) => renderInitialPrompt(client, requestOf(FOLLOW_UP, facts({ factory_runs: [run(over)] })).intent))
      const text = ` handle the review hand-off in ${FOLDER}/factory-runs/r1/backlog-handoff.md`
      assert.deepEqual(requests({}), [`/cfab-planner${text}`, `/cfab-planner${text}`, `$cfab-planner${text}`])
      const onRoadmap = ` roadmap store-ops/launch${text}`
      assert.deepEqual(requests({ follow_up: { roadmap: 'launch' } }), [`/cfab-planner${onRoadmap}`, `/cfab-planner${onRoadmap}`, `$cfab-planner${onRoadmap}`])
    }],
    ['[R11-T24] the other steps are asked as before', () => {
      const attachment = { type: 'feature', ref: 'store-ops/stock-alerts' }
      const asked = [WRITE_RD, WRITE_PLAN, REVIEW, FACTORY].map((step) => requestOf(step, facts()))
      assert.deepEqual(asked.map(({ intent }) => renderInitialPrompt('claude', intent)), [
        '/cfab-planner create rds for feature: stock-alerts in epic: store-ops', '/cfab-planner create plans for feature: stock-alerts in epic: store-ops',
        '/cfab-review r1', '/cfab-factory run for feature: stock-alerts in epic: store-ops'
      ])
      for (const request of asked) assert.deepEqual(request.attachment, attachment)
    }],
    ['[R11-T25] the bot whose card has the button hands over', () => {
      const bots = [on('new', { since: T0 }), on('old', { since: T0 - HOUR })]
      assert.equal(whoHandsOver(FACTORY, WORK, bots, bots[1])?.id, 'old')
      const elsewhere = on('x', { link: { ...ON, feature: 'price-tags' } })
      assert.equal(whoHandsOver(FACTORY, WORK, bots, elsewhere)?.id, 'new')
    }],
    ['[R11-T26] from the feature the latest resting bot of the step before hands over', () => {
      const bots = [
        on('ten', { since: T0 }), on('eleven', { since: T0 + HOUR }), on('factory', { job: 'factory', since: T0 + 2 * HOUR }),
        on('other', { link: { ...ON, feature: 'price-tags' }, since: T0 + 2 * HOUR }), on('busy', { look: 'working', since: T0 + 2 * HOUR })
      ]
      assert.equal(whoHandsOver(FACTORY, WORK, bots)?.id, 'eleven')
    }],
    ['[R11-T27] who hands over depends on the step', () => {
      const bots = [
        on('nothing', { link: { ...ON, did: [] }, since: T0 + HOUR }), on('frd', { link: { ...ON, did: ['create-feature'] } }), on('factory', { job: 'factory' }), on('review', { job: 'review' })
      ]
      const finished = bots.map((bot) => ({ ...bot, look: 'finished' as const }))
      assert.deepEqual([REVIEW, FOLLOW_UP, WRITE_RD].map((step) => whoHandsOver(step, WORK, finished)?.id), ['factory', 'review', 'frd'])
      assert.deepEqual([REVIEW, FOLLOW_UP, WRITE_RD].map((step) => whoHandsOver(step, WORK, bots)?.id), ['factory', 'review', 'frd'])
    }],
    ['[R11-T28] a planner that waits after its turn counts as resting', () => {
      assert.equal(whoHandsOver(FACTORY, WORK, [on('a', { look: 'waiting', need: 'stopped-turn' })])?.id, 'a')
      assert.equal(whoHandsOver(FACTORY, WORK, [on('a', { look: 'waiting', need: 'question' })]), null)
    }],
    ['[R11-T29] without a bot of the step before nobody hands over and there is no box', () => {
      const old = whoHandsOver(FACTORY, WORK, [on('a', { look: 'ended', state: 'exited' })])
      assert.deepEqual([old, handOverBox(old, 'factory', true)], [null, null])
    }],
    ['[R11-T30] the box is ticked at every opening and names both jobs', () => {
      assert.deepEqual(handOverBox(on('a'), 'factory', true), { label: 'End the planner once the factory bot has started', isTicked: true, reason: null })
      assert.equal(handOverBox(on('a', { job: 'factory' }), 'review', false)?.label, 'End the factory bot once the reviewer has started')
    }],
    ['[R11-T31] the box is off and unavailable while the old bot works', () => {
      const boxes = [on('a'), on('a', { look: 'working' }), on('a')].map((old) => handOverBox(old, 'factory', true))
      assert.deepEqual(boxes.map((box) => [box?.isTicked, box?.reason]), [[true, null], [false, 'It is still working.'], [true, null]])
    }],
    ['[R11-T34] only a live and connected bot of the same job and work counts', () => {
      const bots = [
        on('ended', { look: 'ended', state: 'exited' }), on('away', { look: 'not-connected', hold: 'none' }), on('reviewer', { job: 'review' }),
        on('other', { link: { ...ON, feature: 'price-tags' } })
      ]
      assert.equal(secondBot('planner', WORK, 'Stock Alerts', bots, null), null)
    }],
    ['[R11-T36] of several the first by place is offered and they are counted', () => {
      const second = secondBot('planner', WORK, 'Stock Alerts', [5, 2, 9].map((place) => on(`p${place}`, { place })), null)
      assert.deepEqual([second?.bot.id, second?.text], ['p2', '3 planners are already on Stock Alerts.'])
    }],
    ['[R11-T42] a missing or broken hand-off file does not break the feature', async () => {
      const unreadable = await oldStore(account, { text: null }).feature()
      assert.deepEqual([unreadable?.plans.length, unreadable?.factory_runs.length], [1, 1])
      const broken = oldStore(account, { isBroken: true })
      assert.equal((await broken.feature())?.factory_runs.length, 1)
      assert.equal(await broken.step(), null)
    }]
  ]
}
