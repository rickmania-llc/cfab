import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { searchBots } from '../../src/shared/bots/botSearch'
import { tileGuess, tileTime, tileWhere } from '../../src/shared/bots/botText'
import { hasAnswer, wallOrder } from '../../src/shared/bots/crew'
import type { SessionInfo } from '../../src/shared/ipc'
import { aBot, DESKTOP_ROOT, HOUR, MINUTE, T0 } from './fixtures'
import type { Definition } from './runner'

const place = (letter: string): number => T0 - 5 * HOUR + letter.charCodeAt(0) * MINUTE
const bot = (letter: string, over: Partial<SessionInfo> = {}): SessionInfo => aBot({ id: letter, name: letter, place: place(letter), ...over })

const FIVE = [
  bot('A'),
  bot('B', { look: 'waiting', need: 'permission', since: T0, name: 'Cart bot' }),
  bot('C', { look: 'not-connected', hold: 'none', name: 'planner: cart-sync' }),
  bot('D', { look: 'working' }),
  bot('E', { look: 'waiting', need: 'question', since: T0 - HOUR })
]
const ids = (bots: SessionInfo[]): string[] => bots.map(({ id }) => id)

export function wallChecks(): Definition[] {
  return [
    ['[R20-T1] the Wall shows the bots that need the user first and those that are not connected last', () => {
      assert.deepEqual(ids(wallOrder(FIVE)), ['E', 'B', 'A', 'D', 'C'])
    }],
    ['[R20-T2] shells and bots that stopped or ended have no tile', () => {
      assert.deepEqual(ids(wallOrder([
        bot('S', { agentType: 'shell', look: 'working' }), bot('U', { look: 'stopped', need: 'stopped-unexpectedly' }),
        bot('X', { look: 'ended', hold: 'app', state: 'exited' }), bot('D', { look: 'working' })
      ])), ['D'])
    }],
    ['[R20-T3] a tile says how long and where', () => {
      const words = (look: SessionInfo['look'], ago: number, openElsewhere = 0): string[] => {
        const shown = bot('A', { look, since: T0 - ago, openElsewhere })
        return [tileTime(shown, T0), tileWhere(shown)]
      }
      assert.deepEqual([words('waiting', 4 * MINUTE, 1), words('working', 38 * MINUTE), words('resting', 5 * HOUR)[0], words('finished', 5 * MINUTE)[0]],
        [['4 min', '1 terminal'], ['38 min', 'no window'], 'idle 5 h', 'finished 5 min ago'])
    }],
    ['[R20-T4] only a tile whose bot needs the user has the button to answer', () => {
      assert.deepEqual([
        bot('A', { look: 'waiting', need: 'permission' }), bot('B', { look: 'waiting', need: 'stopped-turn' }), bot('C', { look: 'working' }),
        bot('D', { look: 'not-connected', hold: 'none' })
      ].map(hasAnswer), [true, true, false, false])
    }],
    ['[R20-T8] the words an agent of the app is guessed to say never stand on a held bot\'s tile', () => {
      assert.deepEqual([
        bot('A', { look: 'waiting', need: 'permission' }), bot('B', { hold: 'app', look: 'waiting', need: 'question', guessedWords: 'Proceed? (y/n)' })
      ].map(tileGuess), [null, 'Proceed? (y/n)'])
    }],
    ['[R20-T9] the search narrows the Wall and keeps its order', () => {
      assert.deepEqual(ids(wallOrder(searchBots(FIVE, 'cart'))), ['B', 'C'])
    }],
    ['[R20-T10] the Wall\'s own window is called CFAB Wall', () => {
      const page = readFileSync(join(DESKTOP_ROOT, 'src/renderer/command-center/index.html'), 'utf8')
      assert.equal(/<title>(.*)<\/title>/.exec(page)?.[1], 'CFAB Wall')
    }]
  ]
}
