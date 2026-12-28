import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { stripLabel } from '../../src/shared/bots/botText'
import { strip } from '../../src/shared/bots/crew'
import type { SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab } from './doubles'
import { aBot, HOUR, SECOND, stamp, T0 } from './fixtures'
import type { Definition } from './runner'
import { withStarts } from './startLab'

const IDS = ['1111111111111111', '2222222222222222', '3333333333333333']
const EIGHT = T0 - 2 * HOUR
const at = (id: string, hour: number, over: Partial<SessionInfo> = {}): SessionInfo => aBot({ id, place: EIGHT + (hour - 8) * HOUR, ...over })
const FOUR = [at('shell', 7, { agentType: 'shell', job: null, hold: 'app' }), at('9', 9), at('8', 8), at('10', 10)]
const ids = (sessions: readonly SessionInfo[]): string[] => strip(sessions).map(({ id }) => id)
const stripOf = async (lab: Lab): Promise<string[]> => ids(await lab.directory.list())
const crashed = (ago: number): Record<string, unknown> => ({ ended: { at: stamp(T0 - ago), how: 'unexpected', cause: 'crash', exit_code: 1, signal: null } })

export function stripChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R21-T1] the strip has the bots in the order in which they first registered, then the shells', () => {
      assert.deepEqual(ids(FOUR), ['8', '9', '10', 'shell'])
    }],
    ['[R21-T2] a change of status moves no face', () => {
      const changes: Record<string, Partial<SessionInfo>> = {
        10: { look: 'waiting', need: 'permission', since: T0 + SECOND }, 8: { look: 'working', since: T0 + 2 * SECOND }
      }
      assert.deepEqual(ids(FOUR.map((bot) => ({ ...bot, ...changes[bot.id] }))), ['8', '9', '10', 'shell'])
    }],
    ['[R21-T3] a bot keeps its place through a reopening and a restart of the app', async () => {
      const lab = new Lab(account)
      const registered = (index: number): Record<string, unknown> => ({ registered_at: stamp(EIGHT + index * HOUR), started_at: stamp(EIGHT + index * HOUR) })
      // Written the other way round, so that neither the files nor their IDs give the order.
      const [first, second, third] = [IDS[2], IDS[1], IDS[0]]
      for (const [index, id] of [first, second, third].entries()) lab.put(id, { ...lab.live(), ...registered(index) })
      await lab.begin()
      lab.write(first, { ...registered(0), ended: { at: stamp(T0), how: 'ended', cause: 'end', exit_code: 0, signal: null }, revision: 2 })
      lab.write(first, { ...lab.live(), ...registered(0), started_at: stamp(EIGHT + 4 * HOUR), revision: 3 })
      assert.deepEqual(await stripOf(lab), [first, second, third])

      const again = new Lab(account)
      for (const id of IDS) again.put(id, { ...JSON.parse(readFileSync(lab.path(id), 'utf8')) as object, ...pick(again.live()) })
      await again.begin()
      assert.deepEqual(await stripOf(again), [first, second, third])
    }],
    ['[R21-T4] every bot is in the strip, also those Crew cannot open', () => {
      assert.deepEqual(ids([
        at('w', 8, { look: 'working' }), at('r', 9), at('n', 10, { look: 'not-connected', hold: 'none' }),
        at('s', 11, { look: 'stopped', need: 'stopped-unexpectedly' }), at('e', 12, { look: 'ended', state: 'exited' })
      ]), ['w', 'r', 'n', 's'])
    }],
    ['an agent of the app that ended stays in the strip, where it can be restarted or closed', () => {
      assert.deepEqual(ids([at('held', 8, { look: 'ended', state: 'exited' }), at('own', 9, { look: 'ended', state: 'exited', hold: 'app' })]), ['own'])
    }],
    ['[R21-T5] a bot that is dismissed leaves the strip, and one that is reopened stays', () => withStarts(account, {}, async (start) => {
      const { lab } = start
      for (const id of IDS.slice(0, 2)) lab.write(id, crashed(HOUR))
      assert.deepEqual(await stripOf(lab), IDS.slice(0, 2))
      await lab.directory.dismiss([IDS[0]])
      const reopening = lab.directory.reopen([IDS[1]])
      await lab.clock.advance(SECOND)
      start.record(IDS[1], start.terminal.pid, { ended: null, started_at: stamp(lab.clock.now()), revision: 2 })
      await lab.clock.advance(5 * SECOND)
      assert.equal((await reopening)[0].reason, undefined)
      assert.deepEqual(await stripOf(lab), [IDS[1]])
    })],
    ['[R21-T6] each button names its bot and its look', () => {
      const label = stripLabel(aBot({ name: 'Cart bot', look: 'waiting', need: 'permission' }))
      assert.ok(label.includes('Cart bot') && label.includes('waiting for you'), label)
    }],
    ['the label of a button with a face says the job of a bot with a name of its own', () => {
      assert.equal(stripLabel(aBot({ name: 'Cart bot', job: 'factory', look: 'waiting', need: 'permission' })), 'Cart bot, Factory bot, waiting for you: permission')
    }]
  ]
}

/** A process of the second account in place of the one in the first. */
function pick({ helper, agent }: Record<string, unknown>): Record<string, unknown> {
  return { helper, agent }
}
