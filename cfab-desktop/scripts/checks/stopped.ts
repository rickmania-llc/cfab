import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { cardsThatNeedYou, stoppedTogether } from '../../src/shared/bots/stoppedTogether'
import type { ReopenResult, SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, wait } from './doubles'
import { aBot, DAY, HOUR, MINUTE, SECOND, stamp, T0 } from './fixtures'
import type { Definition } from './runner'
import { withStarts, type StartLab } from './startLab'

const ONE = '1111111111111111'
const IDS = [ONE, '2222222222222222', '3333333333333333']
type Ended = NonNullable<SessionInfo['ended']>

/** A bot on the screen that stopped unexpectedly. */
function stopped(id: string, at: number, over: Partial<Ended> = {}): SessionInfo {
  return aBot({
    id, look: 'stopped', need: 'stopped-unexpectedly', state: 'exited', since: at,
    ended: { at, how: 'unexpected', cause: 'helper_gone', exitCode: null, signal: null, ...over }
  })
}

const end = (at: number, cause = 'helper_gone'): Record<string, unknown> => ({ ended: { at: stamp(at), how: 'unexpected', cause, exit_code: null, signal: null } })
const sizes = (bots: SessionInfo[]): number[] => stoppedTogether(bots).map((card) => card.bots.length)
const listed = async (lab: Lab): Promise<string[]> => (await lab.directory.list()).map(({ id }) => id)
const listedEnded = async (lab: Lab): Promise<string[]> => (await lab.directory.listEnded()).map(({ id }) => id).sort()

async function aStoppedLab(account: ThrowawayAccount, ids = [ONE], seenText?: string): Promise<Lab> {
  const lab = new Lab(account, { seenText })
  for (const id of ids) lab.put(id, end(T0))
  return lab.begin()
}

/** Three bots of one card, and what `cfab sessions open` is made to do with each. */
async function reopenAll(start: StartLab, refused?: string): Promise<{ order: number[]; answer: ReopenResult[] }> {
  for (const id of IDS) start.lab.write(id, end(T0))
  const running = start.lab.directory.reopen(IDS)
  const order: number[] = []
  let answer: ReopenResult[] | null = null
  void running.then((given) => { answer = given })
  for (let turn = 0; turn < IDS.length; turn += 1) {
    await start.lab.clock.advance(5 * SECOND)
    await wait()
    order.push(start.terminals.length)
    const { terminal } = start
    const id = terminal.command.at(-1) ?? ''
    if (id === refused) {
      terminal.say('cfab: planner: x is running already\r\n')
      terminal.end(1)
    } else {
      start.record(id, terminal.pid, { ended: null, started_at: stamp(start.lab.clock.now()), revision: 2 })
    }
    await start.lab.clock.advance(SECOND)
    await wait()
  }
  await wait()
  assert.ok(answer, 'reopening has not answered')
  return { order, answer }
}

export function stoppedChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R22-T1] one bot has a card with its reason', () => {
      const cards = stoppedTogether([
        stopped('a', T0 - 4 * HOUR, { cause: 'computer_stopped' }), stopped('b', T0 - 3 * HOUR),
        stopped('c', T0 - 2 * HOUR, { cause: 'crash', exitCode: 1 }), stopped('d', T0 - HOUR, { cause: 'signal', signal: 'SIGKILL' })
      ])
      assert.deepEqual(cards.map(({ bots }) => bots.map(({ id }) => id)), [['a'], ['b'], ['c'], ['d']])
      assert.deepEqual(cards.map(({ reason }) => reason),
        ['The computer shut down.', 'Its helper stopped.', 'It stopped with code 1.', 'It was stopped by SIGKILL.'])
    }],
    ['[R22-T2] bots that stopped together share a card', () => {
      const cards = stoppedTogether([stopped('a', T0), stopped('b', T0 + 30 * SECOND), stopped('c', T0 + MINUTE)])
      assert.deepEqual(cards.map(({ title, bots }) => [title, bots.map(({ id }) => id)]), [['3 bots stopped unexpectedly', ['a', 'b', 'c']]])
    }],
    ['[R22-T3] two minutes are the limit between one end and the next', () => {
      const cards = [119, 120, 121].map((apart) => sizes([stopped('a', T0), stopped('b', T0 + apart * SECOND)]))
      assert.deepEqual(cards, [[2], [2], [1, 1]])
    }],
    ['[R22-T4] a chain of ends is one card however long it is', () => {
      assert.deepEqual(sizes([3, 0, 4, 1, 2].map((place) => stopped(`b${place}`, T0 + place * 110 * SECOND))), [5])
    }],
    ['[R22-T5] ends with different causes do not share a card', () => {
      assert.deepEqual(sizes([stopped('a', T0), stopped('b', T0, { cause: 'computer_stopped' })]), [1, 1])
    }],
    ['[R22-T6] a bot that is only gone has no card', () => {
      assert.deepEqual(stoppedTogether([{ ...stopped('a', T0, { cause: 'gone' }), look: 'ended', need: null }]), [])
    }],
    ['[R22-T7] the shared card stands first under Needs you', () => {
      const waiting = aBot({ id: 'w', look: 'waiting', need: 'permission', since: T0 - DAY })
      const [first, second] = cardsThatNeedYou([waiting, ...['a', 'b', 'c'].map((id) => stopped(id, T0 - MINUTE))])
      assert.ok('bots' in first && first.bots.length === 3)
      assert.equal(second, waiting)
    }],
    ['[R22-T8] dismissing takes a bot out of the list and into the ended ones', async () => {
      const lab = await aStoppedLab(account)
      assert.deepEqual(await listed(lab), [ONE])
      await lab.directory.dismiss([ONE])
      assert.deepEqual([await listed(lab), await listedEnded(lab)], [[], [ONE]])
      const { dismissed } = JSON.parse(readFileSync(lab.seenFile, 'utf8')) as { dismissed: unknown }
      assert.deepEqual(dismissed, { [ONE]: '2026-12-26T10:00:00Z' })
    }],
    ['[R22-T9] a dismissed end is still dismissed after a restart', async () => {
      const lab = await aStoppedLab(account, [ONE], '{"version": 1, "seen": {}, "dismissed": {"1111111111111111": "2026-12-26T10:00:00Z"}}')
      assert.deepEqual([await listed(lab), await listedEnded(lab)], [[], [ONE]])
    }],
    ['[R22-T10] a second end of the same bot shows again', async () => {
      const lab = await aStoppedLab(account)
      await lab.directory.dismiss([ONE])
      assert.deepEqual(await listed(lab), [])
      lab.write(ONE, { ...lab.live(), started_at: stamp(T0 + 30 * MINUTE), revision: 2 })
      await lab.clock.advance(HOUR)
      lab.write(ONE, { ...end(T0 + HOUR), revision: 3 })
      assert.deepEqual((await lab.directory.list()).map(({ id, need }) => [id, need]), [[ONE, 'stopped-unexpectedly']])
      await lab.directory.dismiss([ONE])
      assert.deepEqual(await listed(lab), [])
    }],
    ['[R22-T11] dismissing a shared card dismisses all its bots', async () => {
      const lab = await aStoppedLab(account, IDS)
      assert.equal((await listed(lab)).length, 3)
      await lab.directory.dismiss(IDS)
      assert.deepEqual([await listed(lab), await listedEnded(lab)], [[], IDS])
    }],
    ['[R22-T12] dismissing a bot that runs does nothing', async () => {
      const lab = await new Lab(account).begin()
      lab.write(ONE, lab.live())
      await lab.directory.dismiss([ONE])
      assert.deepEqual((await lab.directory.list()).map(({ id, need }) => [id, need]), [[ONE, 'stopped-turn']])
    }],
    ['[R22-T13] after seven days the card goes by itself while the app runs', async () => {
      const lab = new Lab(account)
      lab.put(ONE, end(lab.clock.now() - 7 * DAY + MINUTE))
      await lab.begin()
      assert.deepEqual(await listed(lab), [ONE])
      await lab.clock.advance(2 * MINUTE)
      assert.equal(lab.sentAt.length, 1)
      assert.deepEqual(await listed(lab), [])
    }],
    ['[R22-T14] reopen all starts the bots one after the other', () => withStarts(account, {}, async (start) => {
      const { order, answer } = await reopenAll(start)
      assert.deepEqual(order, [1, 2, 3])
      assert.deepEqual(answer.map(({ id, reason }) => [id, reason]), IDS.map((id) => [id, undefined]))
    })],
    ['[R22-T15] a bot that cannot be reopened stays with its reason and does not stop the others', () => withStarts(account, {}, async (start) => {
      const { answer } = await reopenAll(start, IDS[1])
      assert.deepEqual(answer.map(({ session, reason }) => [session?.id, reason]),
        [[IDS[0], undefined], [undefined, 'planner: x is running already'], [IDS[2], undefined]])
      const left = (await start.lab.directory.list()).filter(({ need }) => need === 'stopped-unexpectedly')
      assert.deepEqual(stoppedTogether(left).map(({ bots }) => bots.map(({ id }) => id)), [[IDS[1]]])
    })],
    ['[R22-T16] stopping unexpectedly raises no notification', () => withStarts(account, {}, async (start) => {
      start.lab.write(ONE, { ...start.lab.live(), status: { state: 'working', kind: null, report: 'busy', source: 'agent', since: stamp(T0) } })
      await start.lab.clock.advance(SECOND)
      start.lab.write(ONE, { ...end(start.lab.clock.now()), revision: 2 })
      await start.lab.clock.advance(SECOND)
      assert.equal((await start.lab.directory.list())[0].need, 'stopped-unexpectedly')
      assert.deepEqual(start.told, [])
    })]
  ]
}
