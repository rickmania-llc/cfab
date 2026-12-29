import assert from 'node:assert/strict'
import { chmodSync, existsSync, readFileSync } from 'node:fs'
import type { BotNeed, SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { appSessions, Lab, settled, type LabOptions } from './doubles'
import { aBot, HOUR, SECOND, SID, stamp, T0 } from './fixtures'
import { HandWindow, MadeUpHelper } from './madeUpHelper'
import type { Definition } from './runner'
import { openView, type OpenView } from './viewLab'

const ONE = '1111111111111111'
const TWO = '2222222222222222'
const STOPPED_AT = stamp(T0)
const status = (state: string, over: Record<string, unknown> = {}): Record<string, unknown> => ({
  status: { state, kind: null, report: state, source: 'agent', since: STOPPED_AT, ...over }
})
const WORKING = status('working', { since: stamp(T0 - 60 * SECOND) })
const seenText = (seen: Record<string, string>): string => JSON.stringify({ version: 1, seen, dismissed: {} })
const kept = (lab: Lab): { seen: Record<string, string> } => JSON.parse(readFileSync(lab.seenFile, 'utf8')) as { seen: Record<string, string> }

async function lookOf(lab: Lab, id = SID): Promise<[string, BotNeed | null]> {
  const found = (await lab.directory.list()).find((session) => session.id === id)
  assert.ok(found, `${id} is not in the list`)
  return [found.look, found.need]
}

/** The same session goes on with something else in its record. */
async function becomes(lab: Lab, over: Record<string, unknown>, id = SID): Promise<void> {
  const record = lab.store.get(id)
  lab.write(id, { ...record, revision: Number(record?.revision) + 1, ...over })
  await lab.clock.advance(SECOND)
}

async function aStopped(account: ThrowawayAccount, options: LabOptions = {}, id = SID, over: Record<string, unknown> = {}): Promise<{ lab: Lab; helper: MadeUpHelper }> {
  const lab = await new Lab(account, { looksForInput: true, ...options }).begin()
  const helper = lab.bot(id, over)
  lab.store.readAll()
  await settled()
  return { lab, helper }
}

async function aWorkingView(account: ThrowawayAccount, isFocused: boolean): Promise<OpenView> {
  const lab = await new Lab(account, { looksForInput: true }).begin()
  const window = new HandWindow()
  if (isFocused) lab.directory.windowFocused(window.contents)
  const view = await openView(lab, { window, over: WORKING })
  assert.deepEqual(await lookOf(lab), ['working', null])
  return view
}

const controls = (helper: MadeUpHelper): MadeUpHelper['sides'] =>
  helper.sides.filter((side) => side.messages('hello')[0]?.role === 'control')

async function throwsNothing(act: () => Promise<void>): Promise<void> {
  const unhandled: unknown[] = []
  const keep = (reason: unknown): void => void unhandled.push(reason)
  process.on('unhandledRejection', keep)
  try {
    await act()
    await settled()
  } finally {
    process.off('unhandledRejection', keep)
  }
  assert.deepEqual(unhandled, [])
}

export function seeingChecks(account: ThrowawayAccount): Definition[] {
  const anAppPlanner = (): SessionInfo => aBot({ id: 'app-1', hold: 'app', since: T0, spawnedAt: T0 - HOUR })
  return [
    ['[R19-T1] a stop in front of the user is seen at once', async () => {
      const { lab } = await aWorkingView(account, true)
      await becomes(lab, status('idle'))
      assert.deepEqual(await lookOf(lab), ['finished', null])
    }],
    ['[R19-T2] opening a stopped planner in the window with the focus makes it finished, not resting', async () => {
      const { lab } = await aStopped(account)
      assert.deepEqual(await lookOf(lab), ['waiting', 'stopped-turn'])
      const window = new HandWindow()
      lab.directory.windowFocused(window.contents)
      await openView(lab, { window })
      assert.deepEqual(await lookOf(lab), ['finished', null])
      await lab.directory.rest([SID])
      assert.deepEqual(await lookOf(lab), ['resting', null])
    }],
    ['[R19-T3] a view in a window without the focus does not make the stop seen', async () => {
      const { lab } = await aWorkingView(account, false)
      await becomes(lab, status('idle'))
      assert.deepEqual(await lookOf(lab), ['waiting', 'stopped-turn'])
    }],
    ['[R19-T4] the stop is seen when the window with the view gets the focus later', async () => {
      const { lab, window } = await aWorkingView(account, false)
      await becomes(lab, status('idle'))
      assert.equal((await lookOf(lab))[1], 'stopped-turn')
      lab.directory.windowFocused(window.contents)
      assert.equal((await lookOf(lab))[1], null)
    }],
    ['[R19-T5] a tile does not make a stop seen', async () => {
      const { lab } = await aStopped(account)
      const window = new HandWindow()
      lab.directory.windowFocused(window.contents)
      await openView(lab, { window, role: 'passive' })
      assert.equal(lab.gate.joined(SID), 1)
      await lab.clock.advance(10 * SECOND)
      assert.equal((await lookOf(lab))[1], 'stopped-turn')
    }],
    ['[R19-T6] an open bot that is not on the screen does not make a stop seen', async () => {
      const { lab } = await aStopped(account)
      const window = new HandWindow()
      lab.directory.windowFocused(window.contents)
      await openView(lab, { window, args: { seen: { isShown: false, isPageShown: true, isDocumentVisible: true } } })
      await lab.clock.advance(10 * SECOND)
      assert.equal((await lookOf(lab))[1], 'stopped-turn')
    }],
    ['[R19-T7] typing in a terminal after the stop makes it seen', async () => {
      const { lab, helper } = await aStopped(account)
      await lab.clock.advance(SECOND)
      assert.equal((await lookOf(lab))[1], 'stopped-turn')
      assert.equal(controls(helper)[0]?.messages('info').length, 1)
      controls(helper)[0].say('info', { windows: { open: 1, last_input_at: stamp(T0 + SECOND) } })
      assert.equal((await lookOf(lab))[1], null)
    }],
    ['[R19-T8] the input that began the turn, or came in the second of the stop, does not count', async () => {
      for (const last of [stamp(T0 - 30 * SECOND), STOPPED_AT, null]) {
        const { lab, helper } = await aStopped(account)
        await lab.clock.advance(SECOND)
        assert.equal(controls(helper)[0]?.messages('info').length, 1)
        controls(helper)[0].say('info', { windows: { open: 1, last_input_at: last } })
        assert.equal((await lookOf(lab))[1], 'stopped-turn', String(last))
      }
    }],
    ['[R19-T9] the look-up asks every five seconds over a connection that is no window', async () => {
      const { lab, helper } = await aStopped(account)
      const asked: number[] = []
      for (let half = 0; half < 24; half += 1) {
        await lab.clock.advance(SECOND / 2)
        const count = controls(helper)[0]?.messages('info').length ?? 0
        while (asked.length < count) asked.push(lab.clock.now())
      }
      assert.deepEqual(helper.sides.map((side) => side.messages('hello')[0].role), ['control'])
      assert.ok(asked.length >= 2, JSON.stringify(asked))
      assert.ok(asked.every((at, index) => index === 0 || at - asked[index - 1] >= 5 * SECOND), JSON.stringify(asked))
    }],
    ['[R19-T10] only bots that typing can change are asked', async () => {
      const lab = await new Lab(account, { looksForInput: true, sessions: [anAppPlanner()] }).begin()
      const helpers = [
        lab.bot('a1', WORKING), lab.bot('a2', { ...status('idle'), type: 'factory' }), lab.bot('a3', status('waiting', { kind: 'permission' })),
        lab.bot('a4', { connection: 'not_connected' })
      ]
      lab.store.readAll()
      await lab.clock.advance(20 * SECOND)
      assert.equal((await lookOf(lab, 'app-1'))[1], 'stopped-turn')
      assert.deepEqual(helpers.map(({ sides }) => sides.length), [0, 0, 0, 0])
    }],
    ['[R19-T11] the look-up ends with the need', async () => {
      const { lab, helper } = await aStopped(account)
      await lab.clock.advance(6 * SECOND)
      const [side] = controls(helper)
      assert.equal(side?.isClosed, false)
      await becomes(lab, status('working', { since: stamp(lab.clock.now()) }))
      assert.equal(side.isClosed, true)
      const asked = side.messages('info').length
      await lab.clock.advance(20 * SECOND)
      assert.deepEqual([side.messages('info').length, helper.sides.length], [asked, 1])
    }],
    ['[R19-T12] a helper that does not answer changes nothing', () => throwsNothing(async () => {
      for (const takes of [true, false]) {
        const { lab, helper } = await aStopped(account)
        helper.takes = takes
        await lab.clock.advance(30 * SECOND)
        assert.ok(helper.sides.length > 0)
        assert.equal((await lookOf(lab))[1], 'stopped-turn')
      }
    })],
    ['[R19-T13] set to resting makes the stop seen', async () => {
      const lab = await new Lab(account, { looksForInput: true }).begin()
      lab.bot(ONE)
      lab.bot(TWO, status('idle', { source: 'screen' }))
      lab.store.readAll()
      assert.deepEqual([(await lookOf(lab, ONE))[1], (await lookOf(lab, TWO))[1]], ['stopped-turn', 'quiet'])
      await lab.directory.rest([ONE, TWO])
      for (const id of [ONE, TWO]) assert.deepEqual(await lookOf(lab, id), ['resting', null])
    }],
    ['[R19-T14] set to resting does not take away a question that needs an answer', async () => {
      const lab = await new Lab(account, { looksForInput: true }).begin()
      const needs = ['permission', 'question', 'auth'] as const
      const window = new HandWindow()
      lab.directory.windowFocused(window.contents)
      for (const need of needs) lab.bot(need, status('waiting', { kind: need }))
      lab.store.readAll()
      for (const need of needs) {
        await lab.directory.rest([need])
        await openView(lab, { id: need, window })
      }
      await lab.clock.advance(SECOND)
      for (const need of needs) assert.deepEqual(await lookOf(lab, need), ['waiting', need])
    }],
    ['[R19-T15] set to resting for a bot nobody knows does nothing', async () => {
      const { lab } = await aStopped(account)
      await lab.directory.rest(['ffffffffffffffff'])
      await lab.directory.rest([SID])
      assert.deepEqual(kept(lab).seen, { [SID]: STOPPED_AT })
    }],
    ['[R19-T16] typing in a bot the app holds makes its stop seen', async () => {
      const written: string[] = []
      const none = (): void => {}
      const app = appSessions([anAppPlanner()], { attachView: none, detachView: none, write: (_id, _window, text) => void written.push(text) })
      const lab = await new Lab(account, { app }).begin()
      const window = new HandWindow()
      lab.directory.attachView('app-1', window.contents, 'interactive')
      assert.equal((await lookOf(lab, 'app-1'))[1], 'stopped-turn')
      lab.directory.write('app-1', window.contents, 'x')
      assert.deepEqual(written, ['x'])
      assert.equal((await lookOf(lab, 'app-1'))[1], null)
    }],
    ['[R19-T17] the next stop after a seen one needs the user again', async () => {
      const { lab } = await aStopped(account)
      await lab.directory.rest([SID])
      assert.deepEqual(await lookOf(lab), ['resting', null])
      await becomes(lab, status('working', { since: stamp(T0 + 20 * 60 * SECOND) }))
      await becomes(lab, status('idle', { since: stamp(T0 + 30 * 60 * SECOND) }))
      assert.deepEqual(await lookOf(lab), ['waiting', 'stopped-turn'])
    }],
    ['[R19-T18] a factory bot is finished as soon as it stops', async () => {
      const { lab, helper } = await aStopped(account, {}, SID, { ...WORKING, type: 'factory' })
      await becomes(lab, status('idle'))
      await lab.clock.advance(20 * SECOND)
      assert.deepEqual(await lookOf(lab), ['finished', null])
      assert.equal(helper.sides.length, 0)
    }],
    ['[R19-T19] what was seen is kept as the text of the record', async () => {
      const { lab } = await aStopped(account, {}, ONE)
      await lab.directory.rest([ONE])
      assert.deepEqual(JSON.parse(readFileSync(lab.seenFile, 'utf8')), {
        version: 1, seen: { [ONE]: '2026-12-26T10:00:00Z' }, dismissed: {}, rested: { [ONE]: '2026-12-26T10:00:00Z' }
      })
    }],
    ['[R19-T20] seen stops are still known after a restart of the app', async () => {
      const before = await aStopped(account, {}, ONE)
      await before.lab.directory.rest([ONE])
      const lab = new Lab(account, { seenText: readFileSync(before.lab.seenFile, 'utf8') })
      lab.bot(ONE)
      await lab.begin()
      assert.deepEqual(await lookOf(lab, ONE), ['resting', null])
    }],
    ['a finished bot is still finished after a restart of the app, and one set to resting still rests', async () => {
      const before = await new Lab(account).begin()
      for (const id of [ONE, TWO]) before.bot(id, { type: 'factory' })
      before.store.readAll()
      assert.deepEqual([(await lookOf(before, ONE))[0], (await lookOf(before, TWO))[0]], ['finished', 'finished'])
      await before.directory.rest([ONE])
      const lab = new Lab(account, { seenText: readFileSync(before.seenFile, 'utf8') })
      for (const id of [ONE, TWO]) lab.bot(id, { type: 'factory' })
      await lab.begin()
      assert.deepEqual([(await lookOf(lab, ONE))[0], (await lookOf(lab, TWO))[0]], ['resting', 'finished'])
    }],
    ['what rested before the update still rests, and what stops after it is finished', async () => {
      const first = '2026-12-26T09:00:00.000Z'
      const lab = new Lab(account, { seenText: JSON.stringify({ version: 1, first_start: first, seen: {}, dismissed: {} }) })
      lab.bot(ONE, { type: 'factory' })
      await lab.begin()
      lab.seen.noteStart()
      assert.deepEqual(await lookOf(lab, ONE), ['resting', null])
      const text = JSON.parse(readFileSync(lab.seenFile, 'utf8')) as { first_start: string; rested_until: string }
      assert.equal(text.first_start, first)
      await becomes(lab, status('idle', { since: stamp(Date.parse(text.rested_until) + HOUR) }), ONE)
      assert.deepEqual(await lookOf(lab, ONE), ['finished', null])
    }],
    ['[R19-T21] a file that is broken or missing counts as empty', async () => {
      for (const text of ['{oops', '[1]', '{"version": 1, "seen": "x"}', undefined]) {
        const lab = new Lab(account, { seenText: text })
        lab.bot(SID)
        await lab.begin()
        assert.equal((await lookOf(lab))[1], 'stopped-turn', text)
      }
    }],
    ['[R19-T22] entries of records that are gone are dropped at the start', async () => {
      const lab = new Lab(account, { seenText: seenText({ [ONE]: STOPPED_AT, [TWO]: STOPPED_AT }) })
      lab.bot(ONE)
      lab.bot(SID)
      await lab.begin()
      await lab.directory.rest([SID])
      assert.deepEqual(kept(lab).seen, { [ONE]: STOPPED_AT, [SID]: STOPPED_AT })
    }],
    ['[R19-T23] nothing is dropped when the records could not be read', async () => {
      const lab = new Lab(account, { seenText: seenText({ [ONE]: STOPPED_AT, [TWO]: STOPPED_AT }) })
      chmodSync(lab.records, 0o755)
      await lab.begin()
      assert.ok(lab.store.refusedBecause())
      lab.seen.see(SID, STOPPED_AT)
      assert.deepEqual(kept(lab).seen, { [ONE]: STOPPED_AT, [TWO]: STOPPED_AT, [SID]: STOPPED_AT })
    }],
    ['[R19-T24] the entry of a record that is unreadable or of a higher version is kept', async () => {
      const lab = new Lab(account, { seenText: seenText({ [ONE]: STOPPED_AT, [TWO]: STOPPED_AT }) })
      lab.put(ONE, '{oops')
      lab.put(TWO, { record_version: 2 })
      lab.bot(SID)
      await lab.begin()
      await lab.directory.rest([SID])
      assert.deepEqual(kept(lab).seen, { [ONE]: STOPPED_AT, [TWO]: STOPPED_AT, [SID]: STOPPED_AT })
    }],
    ['[R19-T25] the file is swapped in whole', async () => {
      const text = seenText({ [ONE]: STOPPED_AT })
      let swaps = 0
      const rename = (): void => {
        swaps += 1
        throw new Error('interrupted')
      }
      const lab = new Lab(account, { seenText: text, rename })
      lab.bot(ONE)
      lab.bot(SID)
      await lab.begin()
      await lab.directory.rest([SID])
      assert.equal(swaps, 1)
      assert.equal(readFileSync(lab.seenFile, 'utf8'), text)
    }],
    ['[R19-T26] a file that cannot be written does not undo what the user saw', () => throwsNothing(async () => {
      const { lab } = await aStopped(account)
      chmodSync(`${lab.root}/data`, 0o500)
      await lab.directory.rest([SID])
      await lab.clock.advance(HOUR)
      assert.deepEqual(await lookOf(lab), ['resting', null])
      assert.equal(existsSync(lab.seenFile), false)
    })]
  ]
}
