import assert from 'node:assert/strict'
import { join } from 'node:path'
import { BotRuns } from '../../src/main/sessions/botRuns'
import { getRun, getRuns } from '../../src/main/store/loaders/factory'
import type { SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { cardOf } from '../../src/shared/bots/botCard'
import { CliInvoker } from '../../src/main/cli/CliInvoker'
import { countOf, IndexProgress } from '../../src/main/sessions/indexProgress'
import { HandClock, Lab, wait } from './doubles'
import { aBot, HOUR, MINUTE, SECOND, SID, stamp, STORE, T0 } from './fixtures'
import { HandWindow } from './madeUpHelper'
import { aPermission, FollowLab } from './requests'
import { openView } from './viewLab'
import type { Definition } from './runner'
import { putFile } from './startLab'

const TWO = '4b7e2d1c9a8f6053'

function requirements(done: number, total: number): string {
  return Array.from({ length: total }, (_, index) =>
    `## Requirement ${index + 1}: r${index + 1}\n\n- **Status**: ${index < done ? 'complete' : 'pending'}\n`).join('\n')
}

function putRun(store: string, id: string, session: string, done: number, over: Record<string, unknown> = {}): void {
  const at = join(store, 'factory/runs', id)
  putFile(join(at, 'run-state.json'), JSON.stringify({
    run_id: id, status: 'running', phase: 'executing', pipeline_version: 'v2', test_contract: { status: 'complete' }, requirement_count: 9,
    session: { id: session }, ...over
  }))
  putFile(join(at, 'progress.md'), `<!-- requirement_count: 9 -->\n\n${requirements(done, 9)}`)
}

async function aCrew(account: ThrowawayAccount): Promise<{ lab: Lab; store: string }> {
  let store = ''
  const runs = new BotRuns({ store: async () => store, runs: (at) => getRuns(at), run: (at, id) => getRun(at, id) })
  const lab = await new Lab(account, { runs, store: async () => store }).begin()
  store = join(lab.root, 'store')
  return { lab, store }
}

const runOf = async (lab: Lab, id: string): Promise<SessionInfo['run']> => (await lab.directory.list()).find((bot) => bot.id === id)?.run

const PAUSED = { phase: 'testing', testing_pause: { step: 'deploy', reason: 'The device does not answer', check: 'Its cable', paused_at: stamp(T0) } }
const PLACE = { epic_slug: 'store-ops', feature_slug: 'stock-alerts' }

async function botOf(lab: Lab, id = SID): Promise<SessionInfo> {
  const found = (await lab.directory.list()).find((bot) => bot.id === id)
  assert.ok(found, `${id} is not in the list`)
  return found
}

/** A working index bot on storefront, and others on another project. */
async function anIndexing(account: ThrowawayAccount, others: Record<string, string> = {}, read?: () => Promise<unknown>): Promise<{ lab: Lab; asked: [string, number][] }> {
  const asked: [string, number][] = []
  const clock = new HandClock(T0 + MINUTE)
  const indexing: IndexProgress = new IndexProgress({ clock, onChanged: () => lab.directory.changed(), read: async (project) => {
    asked.push([project, clock.now()])
    return read ? read() : { directories: { documented: 34, total: 52 } }
  } })
  const lab: Lab = new Lab(account, { indexing, clock })
  await lab.begin()
  for (const [id, state] of Object.entries({ [SID]: 'working', ...others })) {
    lab.put(id, {
      ...lab.live(), type: 'index', status: { state, source: 'agent', since: stamp(T0) },
      link: { kind: 'project', project: id === SID ? 'storefront' : 'other', store: STORE, did: [] }
    })
  }
  lab.store.readAll()
  await lab.directory.list()
  return { lab, asked }
}

export function crewRunChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R18-T14] a factory bot carries its run', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 4)
      lab.write(SID, { ...lab.live(), type: 'factory' })
      const run = await runOf(lab, SID)
      assert.deepEqual([run?.id, run?.paused, run?.done, run?.total, run?.steps.length], ['r1', false, 4, 9, 6])
    }],
    ['[R18-T15] a change of the run reaches the bot', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 4)
      lab.write(SID, { ...lab.live(), type: 'factory' })
      await runOf(lab, SID)
      await lab.clock.advance(SECOND)
      await wait()
      await lab.clock.advance(SECOND)
      lab.sentAt.length = 0
      putRun(store, 'r1', SID, 5, { phase: 'testing', testing_pause: { step: 'deploy', reason: 'x', paused_at: '2026-12-26T10:00:00Z' } })
      lab.directory.runsChanged()
      await lab.clock.advance(SECOND)
      await wait()
      await lab.clock.advance(SECOND)
      const run = await runOf(lab, SID)
      assert.deepEqual([run?.done, run?.paused, lab.sentAt.length], [5, true, 1])
    }],
    ['[R18-T16] a run that cannot be read leaves the bot without bars', async () => {
      const { lab, store } = await aCrew(account)
      putFile(join(store, 'factory/runs/r1/run-state.json'), '{oops')
      putRun(store, 'r2', TWO, 1)
      lab.write(SID, { ...lab.live(), type: 'factory', link: { kind: 'run', run_id: 'r1', store } })
      lab.write(TWO, { ...lab.live(), type: 'factory' })
      const list = await lab.directory.list()
      assert.equal(list.length, 2)
      assert.equal(await runOf(lab, SID), undefined)
      assert.equal((await runOf(lab, TWO))?.id, 'r2')
    }],
    ['[R7-T7] a stop before the end is put to rest, and the next one counts again', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 4)
      const live = lab.live()
      lab.write(SID, { ...live, type: 'factory' })
      assert.equal((await botOf(lab)).need, 'run-stopped')
      await lab.directory.rest([SID])
      assert.deepEqual([(await botOf(lab)).look, (await botOf(lab)).need], ['resting', null])
      lab.write(SID, { ...live, type: 'factory', status: { state: 'idle', source: 'agent', since: stamp(T0 + HOUR) } })
      assert.equal((await botOf(lab)).need, 'run-stopped')
    }],
    ['[R7-T8] a failed run is a need with its recorded reason', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 4, { status: 'failed', started_at: stamp(T0), test_contract: { status: 'unavailable', reason: 'The contract could not be written' } })
      lab.write(SID, { ...lab.live(), type: 'factory' })
      const bot = await botOf(lab)
      assert.deepEqual([bot.need, bot.run?.status, bot.run?.reason], ['run-failed', 'failed', 'The contract could not be written'])
    }],
    ['[R7-T9] a failure is put away by dismissing it or by being at the bot', async () => {
      const { lab, store } = await aCrew(account)
      for (const [run, id] of [['r1', SID], ['r2', TWO]]) {
        putRun(store, run, id, 4, { status: 'failed', started_at: stamp(T0) })
        lab.bot(id, { type: 'factory' })
      }
      lab.store.readAll()
      assert.deepEqual([(await botOf(lab)).need, (await botOf(lab, TWO)).need], ['run-failed', 'run-failed'])
      await lab.directory.dismiss([SID])
      const window = new HandWindow()
      lab.directory.windowFocused(window.contents)
      await openView(lab, { id: TWO, window })
      assert.deepEqual([(await botOf(lab)).need, (await botOf(lab, TWO)).need], [null, null])
      assert.deepEqual([(await botOf(lab)).look, (await botOf(lab, TWO)).look], ['resting', 'finished'])
      const runs = new BotRuns({ store: async () => store, runs: (at) => getRuns(at), run: (at, id) => getRun(at, id) })
      const again = await new Lab(account, { after: lab, runs, store: async () => store }).begin()
      assert.deepEqual([(await botOf(again)).need, (await botOf(again, TWO)).need], [null, null])
    }],
    ['[R7-T10] a failed index is a need', async () => {
      const lab = await new Lab(account, { indexFailure: async (project) => (project === 'storefront' ? 'The run was given up.' : null) }).begin()
      const link = { kind: 'project', project: 'storefront', store: STORE, did: [] }
      lab.write(SID, { ...lab.live(), type: 'index', link })
      lab.write(TWO, { ...lab.live(), type: 'index', link: { ...link, project: 'other' } })
      const bot = await botOf(lab)
      assert.deepEqual([bot.need, bot.index?.reason], ['run-failed', 'The run was given up.'])
      assert.deepEqual([(await botOf(lab, TWO)).need, (await botOf(lab, TWO)).index], [null, undefined])
      await lab.directory.dismiss([SID])
      assert.equal((await botOf(lab)).need, null)
    }],
    ['[R10-T30] a paused run belongs only to the bot that drives it', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 4, { ...PAUSED, ...PLACE })
      for (const id of [SID, TWO]) lab.write(id, { ...lab.live(), type: 'factory' })
      const cards = [cardOf(await botOf(lab)), cardOf(await botOf(lab, TWO))]
      assert.deepEqual(cards.map((card) => card?.headline), ['The run is paused', undefined])
      assert.equal((await botOf(lab)).run?.canResume, true)
    }],
    ['[R10-T34] a run of an unknown pipeline cannot be resumed', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 4, { pipeline_version: 'v9' })
      lab.write(SID, { ...lab.live(), type: 'factory' })
      assert.equal((await botOf(lab)).run?.canResume, false)
    }],
    ['[R7-T11] a run of another bot gives no need', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', TWO, 4, { status: 'failed' })
      putRun(store, 'r2', TWO, 4, PAUSED)
      lab.write(SID, { ...lab.live(), type: 'factory' })
      const bot = await botOf(lab)
      assert.deepEqual([bot.run, bot.need], [undefined, null])
    }],
    ['[R7-T12] a finished run stays with its bot', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 9, { started_at: stamp(T0), ...PLACE })
      lab.write(SID, { ...lab.live(), type: 'factory' })
      assert.equal((await runOf(lab, SID))?.status, 'running')
      putRun(store, 'r1', SID, 9, { started_at: stamp(T0), completed_at: stamp(T0 + HOUR), status: 'completed', phase: 'complete', ...PLACE })
      lab.directory.runsChanged()
      const bot = await botOf(lab)
      assert.deepEqual([bot.run?.id, bot.run?.status, bot.run?.epic, bot.run?.feature, bot.need, bot.doing],
        ['r1', 'completed', 'store-ops', 'stock-alerts', null, 'Finished the run'])
    }],
    ['[R7-T13] a run from before the bot\'s last start is not its latest', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 9, { status: 'completed', started_at: stamp(T0 - 5 * HOUR), completed_at: stamp(T0 - 3 * HOUR) })
      lab.write(SID, { ...lab.live(), type: 'factory', started_at: stamp(T0 - HOUR) })
      assert.equal(await runOf(lab, SID), undefined)
    }],
    ['[R7-T14] a finished run is not named in the question before an end', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 9, { status: 'completed', started_at: stamp(T0), completed_at: stamp(T0 + HOUR) })
      putRun(store, 'r2', TWO, 3)
      for (const id of [SID, TWO]) lab.write(id, { ...lab.live(), type: 'factory' })
      const found = await lab.directory.endFacts([SID, TWO])
      assert.deepEqual(found.map(({ id, runs }) => [id, runs.map((run) => run.id)]), [[SID, []], [TWO, ['r2']]])
    }],
    ['[R7-T15] a bot that ended unexpectedly keeps its run', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 4)
      lab.write(SID, { ...lab.live(), type: 'factory', ended: { at: stamp(T0), how: 'unexpected', cause: 'crash', exit_code: 1, signal: null } })
      const bot = await botOf(lab)
      assert.deepEqual([bot.look, bot.need, bot.run?.id], ['stopped', 'stopped-unexpectedly', 'r1'])
    }],
    ['[R7-T16] the run\'s reason and place are there', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 4, { ...PAUSED, ...PLACE })
      lab.write(SID, { ...lab.live(), type: 'factory' })
      const bot = await botOf(lab)
      const { status, paused, reason, pause, epic, feature } = bot.run ?? {}
      assert.deepEqual({ status, paused, reason, pause, epic, feature }, {
        status: 'running', paused: true, reason: 'The device does not answer', pause: { step: 'deploy', check: 'Its cable' }, epic: 'store-ops', feature: 'stock-alerts'
      })
      assert.equal(bot.need, 'run-paused')
    }],
    ['[R7-T18] the first missing document is read from the feature a planner is on', async () => {
      const asked: string[] = []
      const lab = await new Lab(account, { documentsOf: async (epic, feature) => {
        asked.push(`${epic}/${feature}`)
        return { hasFrd: true, hasRd: asked.length > 1, hasPlan: false }
      } }).begin()
      lab.write(SID, lab.live({ type: 'planner' }))
      assert.deepEqual([(await botOf(lab)).step, (await botOf(lab)).step, asked], ['rd', 'rd', ['store-ops/stock-alerts']])
      lab.directory.storeChanged()
      assert.equal((await botOf(lab)).step, 'plan')
    }],
    ['[R7-T20] a run at its requirements and at its test cases says where it is', async () => {
      const { lab, store } = await aCrew(account)
      putRun(store, 'r1', SID, 6)
      lab.write(SID, { ...lab.live(), type: 'factory', status: { state: 'working', source: 'agent', since: stamp(T0) } })
      assert.equal((await botOf(lab)).doing, 'Requirement 7 of 9: r7')
      const cases = Object.fromEntries(['M-1', 'M-2', 'M-3', 'M-4'].map((id) => [id, { human_only: id === 'M-4' ? 'x' : null }]))
      putRun(store, 'r1', SID, 9, { phase: 'testing', testing: { stage: 'initial', e2e_lock: { sha256: 'x', cases } } })
      putFile(join(store, 'factory/runs/r1/evidence/M-1/p1-01-expected.png'), '')
      lab.directory.runsChanged()
      assert.equal((await botOf(lab)).doing, 'Test case 2 of 3')
    }],
    ['the place in the test cases is that of the pass that runs', async () => {
      const { store } = await aCrew(account)
      const at = join(store, 'factory/runs/r1')
      const cases = { 'M-1': {}, 'M-2': {}, '../M-3': {} }
      const placeIn = async (stage: string, passes?: string[]): Promise<unknown> => {
        if (passes) putFile(join(at, 'e2e-results.json'), JSON.stringify({ passes: passes.map((each) => ({ stage: each })), cases: Object.keys(cases).map((id) => ({ id, result: 'pass' })) }))
        putRun(store, 'r1', SID, 9, { phase: 'testing', testing: { stage, e2e_lock: { cases } } })
        return (await getRun(store, 'r1'))?.test_cases
      }
      assert.deepEqual(await placeIn('initial'), { at: 1, total: 3 })
      for (const id of ['M-1', 'M-2']) putFile(join(at, 'evidence', id, 'p1-01-expected.png'), '')
      assert.deepEqual(await placeIn('initial'), { at: 3, total: 3 })
      assert.equal(await placeIn('initial', ['initial']), null)
      assert.equal(await placeIn('round-1', ['initial']), null)
      assert.deepEqual(await placeIn('final', ['initial', 'round-1']), { at: 1, total: 3 })
      putFile(join(at, 'evidence/M-1/p3-01-expected.png'), '')
      assert.deepEqual(await placeIn('final', ['initial', 'round-1']), { at: 2, total: 3 })
    }],
    ['[R7-T23] the line never has words of a request or of the bot', async () => {
      const lab = await new FollowLab(account).bots({ [SID]: { type: 'factory' } })
      await lab.live({ status: { state: 'waiting', kind: 'permission', source: 'agent', since: stamp(T0) }, requests: [aPermission('p-1', 'zebra-4711')] }, SID)
      const bot = await lab.bot(SID)
      assert.equal(bot.requests[0].text, 'zebra-4711')
      assert.equal(bot.doing.includes('zebra-4711'), false)
      const app = aBot({ id: 'app-1', hold: 'app', state: 'waiting-for-input', guessedWords: 'zebra-4711', lastActivity: 'zebra-4711' })
      const [own] = await (await new Lab(account, { sessions: [app] }).begin()).directory.list()
      assert.equal(own.doing.includes('zebra-4711'), false)
    }],
    ['[R7-T28] two screens ask for one index count once', async () => {
      const { lab, asked } = await anIndexing(account)
      await Promise.all([lab.directory.indexShown(SID), lab.directory.indexShown(SID)])
      await lab.clock.advance(SECOND)
      assert.deepEqual(asked, [['storefront', T0 + MINUTE + 200]])
      const bot = await botOf(lab)
      assert.deepEqual([bot.index, bot.doing], [{ mapped: 34, total: 52, reason: null }, '34 of 52 folders mapped'])
      const calls: string[][] = []
      const cli = new CliInvoker({ getCfabDir: async () => '/h/.cfab', spawn: async (argv) => {
        calls.push(argv)
        return { exitCode: 0, stdout: JSON.stringify({ ok: true, verb: 'index progress', data: { directories: { documented: 1, total: 2 } } }), stderr: '', timedOut: false }
      } })
      const result = await cli.getIndexProgress('storefront')
      assert.deepEqual([calls, result.ok && countOf(result.data)], [[['index', 'progress', '--', 'storefront']], { mapped: 1, total: 2 }])
    }],
    ['[R7-T29] the count is asked again only after a change and after ten seconds', async () => {
      const { lab, asked } = await anIndexing(account)
      const from = lab.clock.now()
      for (let second = 0; second < 60; second += 1) {
        if (second % 5 === 0) await lab.directory.indexShown(SID)
        if (second === 3) lab.directory.knowledgeChanged('storefront')
        await lab.clock.advance(SECOND)
      }
      assert.deepEqual(asked.map(([, at]) => at - from), [0, 10 * SECOND])
    }],
    ['[R7-T30] no count is asked without a screen or for a bot that does not work', async () => {
      const { lab, asked } = await anIndexing(account, { [TWO]: 'idle' })
      for (let second = 0; second < 60; second += 1) {
        if (second % 5 === 0) await lab.directory.indexShown(TWO)
        lab.directory.knowledgeChanged(second % 2 ? 'storefront' : 'other')
        await lab.clock.advance(SECOND)
      }
      assert.deepEqual(asked, [])
    }],
    ['[R7-T31] a count that cannot be had leaves the bot as it is', async () => {
      let running = 0
      let most = 0
      const answers = [() => Promise.reject(new Error('no')), async () => ({ directories: 'x' }), async () => null]
      const { lab, asked } = await anIndexing(account, { [TWO]: 'working' }, async () => {
        running += 1
        most = Math.max(most, running)
        await new Promise((resolve) => setImmediate(resolve))
        running -= 1
        return answers[asked.length % 3]()
      })
      for (let turn = 0; turn < 6; turn += 1) {
        await Promise.all([lab.directory.indexShown(SID), lab.directory.indexShown(TWO)])
        for (const project of ['storefront', 'other']) lab.directory.knowledgeChanged(project)
        await lab.clock.advance(5 * SECOND)
      }
      const bot = await botOf(lab)
      assert.deepEqual([bot.index, bot.look, bot.need, most], [undefined, 'working', null, 1])
      assert.ok(asked.length > 2)
    }],
    ['[R7-T32] a run that cannot be read leaves the bot without a run', async () => {
      const { lab, store } = await aCrew(account)
      putFile(join(store, 'factory/runs/r1/run-state.json'), '{oops')
      putRun(store, 'r2', TWO, 1, PAUSED)
      for (const id of [SID, TWO]) lab.write(id, { ...lab.live(), type: 'factory' })
      const bots = [await botOf(lab), await botOf(lab, TWO)]
      assert.deepEqual(bots.map(({ run, need }) => [run?.id, need]), [[undefined, null], ['r2', 'run-paused']])
    }]
  ]
}
