import assert from 'node:assert/strict'
import { statusFactsOf } from '../../src/main/sessions/held/record'
import { botStatus } from '../../src/shared/bots/botStatus'
import { parkedText } from '../../src/shared/bots/botText'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, settled } from './doubles'
import { aRecord, MINUTE, SECOND, SID, stamp, T0 } from './fixtures'
import { MadeUpHelper, spoken } from './madeUpHelper'
import type { Definition } from './runner'
import { aView, openView, type OpenView } from './viewLab'

/** Version 1.0.1 also parks windows that are typed in. */
function olderHelper(): MadeUpHelper {
  return new MadeUpHelper({ answer: spoken('welcome', { version: '1.0.1' }) })
}

function refusing(message?: string): MadeUpHelper {
  return new MadeUpHelper({ answer: spoken('refuse', { message, proto: 2, min_proto: 2 }) })
}

async function parkedView(account: ThrowawayAccount): Promise<OpenView> {
  const view = await aView(account, { helper: olderHelper() })
  view.side.say('parked', { cols: 120, rows: 40 })
  return view
}

export function versionChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R15-T1] a refusal is shown with the helper\'s words and the command', async () => {
      const view = await aView(account, { helper: refusing('this session speaks protocol 2') })
      assert.deepEqual(view.window.told(), [{
        id: SID, what: 'refused',
        text: `This bot can't be opened here: this session speaks protocol 2. In a terminal: cfab sessions open ${SID}`
      }])
    }],
    ['[R15-T2] a refused bot is not tried again and stays in the list', async () => {
      const lab = new Lab(account)
      lab.bot(SID, {}, refusing('no'))
      await lab.begin()
      const [before] = await lab.directory.list()
      const view = await openView(lab)
      await lab.clock.advance(10 * SECOND)
      assert.equal(view.helper.sides.length, 1)
      assert.deepEqual((await lab.directory.list()).map((bot) => [bot.id, bot.look]), [[SID, before.look]])
    }],
    ['[R15-T3] a refusal without words still gives a whole sentence', async () => {
      const view = await aView(account, { helper: refusing(undefined) })
      const [{ text }] = view.window.told('refused')
      assert.ok(text?.includes(`cfab sessions open ${SID}`))
      assert.doesNotMatch(text ?? '', /undefined|null/)
    }],
    ['[R15-T4] a session of 1.0.1 opens like any other', async () => {
      const view = await aView(account, { helper: olderHelper() })
      view.side.output('picture')
      view.type('a')
      await view.lab.clock.advance(20)
      assert.deepEqual(view.window.order(), ['opening 120 40', 'picture'])
      assert.deepEqual(view.side.frames('K'), ['a'])
    }],
    ['[R15-T5] a parked view says whose size it is', async () => {
      const view = await parkedView(account)
      assert.deepEqual(view.window.told('parked'), [{ id: SID, what: 'parked', cols: 120, rows: 40 }])
      assert.equal(parkedText(120, 40), 'This session is 120×40 in another window.')
    }],
    ['[R15-T6] keys typed while a view is parked go nowhere, also later', async () => {
      const view = await parkedView(account)
      view.type('y')
      view.type('\r')
      view.type('\x1b[200~a paste\x1b[201~')
      await view.lab.clock.advance(SECOND)
      assert.deepEqual(view.side.frames('K'), [])
      view.side.say('unparked')
      for (const text of ['settings', 'picture', 'more']) view.side.output(text)
      await view.lab.clock.advance(SECOND)
      assert.deepEqual(view.side.frames('K'), [])
    }],
    ['[R15-T7] keys go out again only after the second output that follows', async () => {
      const view = await parkedView(account)
      view.side.say('unparked')
      view.type('a')
      view.side.output('settings')
      view.type('b')
      view.side.output('picture')
      view.type('c')
      await view.lab.clock.advance(SECOND)
      assert.deepEqual(view.side.frames('K'), ['c'])
    }],
    ['[R15-T8] a view that is parked again before the second output stays closed for keys', async () => {
      const view = await parkedView(account)
      view.side.say('unparked')
      view.side.output('settings')
      view.side.say('parked', { cols: 120, rows: 40 })
      view.type('a')
      await settled()
      assert.deepEqual(view.side.frames('K'), [])
    }],
    ['[R15-T9] the button takes control once', async () => {
      const view = await parkedView(account)
      view.lab.directory.takeControl(view.id, view.window.contents)
      assert.equal(view.side.messages('take_control').length, 1)
    }],
    ['[R15-T10] a parked view that gets the focus does not take control', async () => {
      const view = await parkedView(account)
      view.lab.directory.focus(view.id, view.window.contents, true)
      assert.deepEqual(view.side.messages('take_control'), [])
    }],
    ['[R15-T11] guessed stops of the older versions are never shown as resting unseen', () => {
      for (const version of ['1.0.1', '1.0.2']) {
        for (const type of ['planner', 'factory']) {
          const { helper } = aRecord()
          const record = aRecord({ type, helper: { ...helper, version }, status: { state: 'idle', kind: null, source: 'screen', since: stamp(T0) } })
          const { look, need } = botStatus(statusFactsOf(record), {}, T0 + MINUTE)
          assert.deepEqual([look, need], ['waiting', 'quiet'], `${version} ${type}`)
        }
      }
    }]
  ]
}
