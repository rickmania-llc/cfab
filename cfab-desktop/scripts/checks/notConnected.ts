import assert from 'node:assert/strict'
import { botRule, placeOfClick } from '../../src/shared/bots/botStatus'
import { NOT_CONNECTED } from '../../src/shared/bots/botText'
import { botMenu, countBots, crewGroups } from '../../src/shared/bots/crew'
import type { SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab } from './doubles'
import { aBot, HOUR, SID, T0 } from './fixtures'
import type { Definition } from './runner'

const TWO = '4b7e2d1c9a8f6053'
const lost = (over: Partial<SessionInfo> = {}): SessionInfo => aBot({ look: 'not-connected', hold: 'none', state: 'not-connected', ...over })

export function notConnectedChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R4-T1] a bot that is not connected can be neither opened nor ended nor ticked', () => {
      assert.deepEqual(botRule(lost()), { isOpenable: false, isEndable: false, isTickable: false })
      assert.deepEqual(botRule(aBot()), { isOpenable: true, isEndable: true, isTickable: true })
    }],
    ['[R4-T2] the row says why and what to do', () => {
      assert.equal(NOT_CONNECTED,
        "It was started without the session helper, so it can't be opened here. Exit it in its terminal, then reopen it from the ended bots.")
    }],
    ['[R4-T3] a click on it leads to its row in Crew', () => {
      assert.deepEqual([lost(), aBot({ look: 'stopped', need: 'stopped-unexpectedly' }), aBot()].map(placeOfClick), ['crew', 'crew', 'open'])
    }],
    ['[R4-T4] its menu has no way to open or end it', () => {
      const link = { kind: 'feature', epic: 'checkout-v2', feature: 'cart-sync', title: 'Cart sync', epicTitle: 'Checkout v2', here: true, inBranch: true } as const
      const keys = botMenu(lost({ link })).map(({ key }) => key)
      assert.ok(keys.includes('work'))
      assert.deepEqual(keys.filter((key) => ['open', 'pop-out', 'rest', 'reopen', 'end'].includes(key)), [])
    }],
    ['[R4-T5] such bots stand in the order of the strip', () => {
      const at = (id: string, hours: number, changed: number): SessionInfo => lost({ id, place: T0 - hours * HOUR, since: T0 - changed })
      const [group] = crewGroups([at('08', 2, 1), at('07', 3, 0), at('09', 1, 2)])
      assert.deepEqual([group.key, group.bots.map(({ id }) => id)], ['not-connected', ['07', '08', '09']])
    }],
    ['[R4-T6] asking for its end from anywhere ends nothing', async () => {
      const calls: string[][] = []
      const lab = await new Lab(account, { endSessions: async (ids) => {
        calls.push(ids)
        return ids.map((id) => ({ id, how: 'ended', reason: null }))
      } }).begin()
      lab.write(SID, { ...lab.live(), connection: 'not_connected', helper: null })
      lab.write(TWO, lab.live())
      const [other, held] = await lab.directory.end([SID, TWO])
      assert.deepEqual(calls, [[TWO]])
      assert.ok(other.reason)
      assert.equal(held.reason, null)
    }],
    ['[R4-T7] it is counted as a bot but never as one that needs the user', () => {
      assert.deepEqual(countBots([lost()]), { bots: 1, needYou: 0 })
    }]
  ]
}
