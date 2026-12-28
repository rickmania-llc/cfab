import assert from 'node:assert/strict'
import { join } from 'node:path'
import { BotRuns } from '../../src/main/sessions/botRuns'
import { getRun, getRuns } from '../../src/main/store/loaders/factory'
import type { SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, wait } from './doubles'
import { SECOND, SID } from './fixtures'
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
    }]
  ]
}
