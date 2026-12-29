import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { stripLabel } from '../../src/shared/bots/botText'
import { isStripBusy, strip, stripHeld, stripMark, type StripGroup } from '../../src/shared/bots/crew'
import type { BotLook, BotNeed, SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { appSessions, Lab, settled } from './doubles'
import { aBot, HOUR, SECOND, stamp, T0 } from './fixtures'
import { HandWindow } from './madeUpHelper'
import type { Definition } from './runner'
import { withStarts } from './startLab'
import { openView, viewArgs, type OpenView } from './viewLab'

const IDS = ['1111111111111111', '2222222222222222', '3333333333333333']
const EIGHT = T0 - 2 * HOUR
const at = (id: string, hour: number, over: Partial<SessionInfo> = {}): SessionInfo => aBot({ id, place: EIGHT + (hour - 8) * HOUR, ...over })
const FOUR = [at('shell', 7, { agentType: 'shell', job: null, hold: 'app' }), at('9', 9), at('8', 8), at('10', 10)]
const idsOf = (groups: readonly StripGroup[]): string[] => groups.flatMap(({ sessions }) => sessions.map(({ id }) => id))
const ids = (sessions: readonly SessionInfo[]): string[] => idsOf(strip(sessions))
const grouped = (sessions: readonly SessionInfo[]): string[][] => strip(sessions).map((group) => group.sessions.map(({ id }) => id))
const stripOf = async (lab: Lab): Promise<string[]> => ids(await lab.directory.list())
const working = { look: 'working' } as const
const asking = { look: 'waiting', need: 'question' } as const
const aShell = (id: string, hour: number, over: Partial<SessionInfo> = {}): SessionInfo => at(id, hour, { agentType: 'shell', job: null, hold: 'app', ...over })
const crashed = (ago: number): Record<string, unknown> => ({ ended: { at: stamp(T0 - ago), how: 'unexpected', cause: 'crash', exit_code: 1, signal: null } })

export function stripChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R21-T1] the strip has the bots in the order in which they first registered, then the shells', () => {
      assert.deepEqual(ids(FOUR), ['8', '9', '10', 'shell'])
    }],
    ['[R21-T2] a change of status moves a face to the group it now belongs to', () => {
      const changes: Record<string, Partial<SessionInfo>> = {
        10: { look: 'waiting', need: 'permission', since: T0 + SECOND }, 8: { look: 'working', since: T0 + 2 * SECOND }
      }
      assert.deepEqual(ids(FOUR.map((bot) => ({ ...bot, ...changes[bot.id] }))), ['10', '8', '9', 'shell'])
    }],
    ['[R21-T3] a bot keeps its place through a reopening and a restart of the app', async () => {
      const lab = new Lab(account)
      // All work, so that they share one group and only the place orders them.
      const status = { state: 'working', kind: null, source: 'hook', since: stamp(T0) }
      const registered = (index: number): Record<string, unknown> => ({ registered_at: stamp(EIGHT + index * HOUR), started_at: stamp(EIGHT + index * HOUR), status })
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
      ]), ['s', 'w', 'r', 'n'])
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
    }],
    ...groupChecks(),
    ...busyChecks(),
    ...markChecks(),
    ...otherWindowChecks(account)
  ]
}

function groupChecks(): Definition[] {
  return [
    ['[R7-T1][F7-T1] the faces stand in six groups', () => {
      assert.deepEqual(grouped([
        aShell('shell', 8), at('lost', 9, { look: 'not-connected', hold: 'none' }), at('rests', 10), at('done', 13, { look: 'finished' }), at('works', 11, working),
        at('asks', 12, { look: 'waiting', need: 'permission' })
      ]), [['asks'], ['works'], ['done'], ['rests'], ['lost'], ['shell']])
    }],
    ['[R7-T2][F7-T2] within a group the place decides and not the time of the last change', () => {
      assert.deepEqual(grouped([
        at('10', 10, { ...working, since: T0 - 3 * HOUR }), at('8', 8, { ...working, since: T0 }), at('9', 9, { ...working, since: T0 - HOUR })
      ]), [['8', '9', '10']])
    }],
    ['among the finished and the resting ones the last to stop is on top', () => {
      const three = (look: BotLook): SessionInfo[] =>
        [at(`${look} 8`, 8, { look, since: T0 - HOUR }), at(`${look} 9`, 9, { look, since: T0 }), at(`${look} 10`, 10, { look, since: T0 - 2 * HOUR })]
      assert.deepEqual(grouped([...three('resting'), ...three('finished')]),
        [['finished 9', 'finished 8', 'finished 10'], ['resting 9', 'resting 8', 'resting 10']])
    }],
    ['[R7-T3][F7-T3] a change of the look moves a face only to its new group', () => {
      const three = (over: Partial<SessionInfo> = {}): SessionInfo[] => [at('8', 8), at('9', 9), at('10', 10, over)]
      assert.deepEqual(grouped(three()), [['8', '9', '10']])
      assert.deepEqual(grouped(three(working)), [['10'], ['8', '9']])
    }],
    ['[R7-T4][F7-T4] a bot that stopped unexpectedly stands with those that need the user', () => {
      assert.deepEqual(grouped([at('9', 9, asking), at('8', 8, { look: 'stopped', need: 'stopped-unexpectedly' }), at('7', 7)]), [['8', '9'], ['7']])
    }],
    ['[R7-T5][F7-T5] an ended bot the app held stands with those that are not connected', () => {
      const ended = { look: 'ended', state: 'exited' } as const
      assert.deepEqual(grouped([
        at('own', 8, { ...ended, hold: 'app' }), at('held', 9, ended), at('lost', 10, { look: 'not-connected', hold: 'none' }), at('rests', 11)
      ]), [['rests'], ['own', 'lost']])
    }],
    ['[R7-T6][F7-T6] a shell that waits for input stays among the shells', () => {
      assert.deepEqual(grouped([aShell('shell', 8, { look: 'waiting', state: 'waiting-for-input' }), at('rests', 9)]), [['rests'], ['shell']])
    }],
    ['[R7-T7][F7-T7] no face is lost and none stands twice', () => {
      const looks: BotLook[] = ['working', 'waiting', 'finished', 'resting', 'not-connected', 'stopped', 'ended']
      const needs: (BotNeed | null)[] = [null, 'permission', 'question', 'auth', 'stopped-turn', 'quiet', 'stopped-unexpectedly']
      const all = looks.flatMap((look) => needs.map((need) => at(`${look} ${need}`, 9, { look, need, hold: 'app' })))
      all.push(aShell('one', 8), aShell('other', 9))
      assert.deepEqual(ids(all).sort(), all.map(({ id }) => id).sort())
    }],
    ['[R7-T8][F7-T8] only groups with a face are there, so a line stands only between two of them', () => {
      const [bot, shell] = [at('works', 8, working), aShell('shell', 9)]
      assert.deepEqual([[bot, shell], [bot], []].map((sessions) => strip(sessions).length), [2, 1, 0])
    }]
  ]
}

function busyChecks(): Definition[] {
  const [a, b, c] = [at('a', 8, working), at('b', 9), at('c', 10)]
  const never = { pointerMovedAt: null, hasFocus: false, isMenuOpen: false }
  return [
    ['[R7-T9][F7-T9] the order holds still while the user is busy in the bar', () => {
      const held = stripHeld(strip([a, b, c]), strip([a, b, { ...c, ...asking }]))
      assert.deepEqual(idsOf(held), ['a', 'b', 'c'])
      const last = held.flatMap(({ sessions }) => sessions)[2]
      assert.deepEqual([last.look, last.need], ['waiting', 'question'])
    }],
    ['[R7-T10][F7-T10] a face that is gone leaves while the order holds still', () => {
      assert.deepEqual(idsOf(stripHeld(strip([a, b, c]), strip([a, c]))), ['a', 'c'])
      assert.deepEqual(stripHeld(strip([a, b]), strip([b])).length, 1)
    }],
    ['[R7-T11][F7-T11] a new face comes at the end while the order holds still', () => {
      const shell = aShell('shell', 7)
      const d = at('d', 6, asking)
      assert.deepEqual(idsOf(stripHeld(strip([a, b, shell]), strip([a, b, shell, d]))), ['a', 'b', 'shell', 'd'])
      assert.deepEqual(idsOf(stripHeld([], strip([d]))), ['d'])
    }],
    ['[R7-T12][F7-T12] afterwards the new order is taken at once', () => {
      const now = [a, b, { ...c, ...asking }]
      assert.deepEqual(idsOf(stripHeld(strip([a, b, c]), strip(now))), ['a', 'b', 'c'])
      assert.deepEqual(ids(now), ['c', 'a', 'b'])
    }],
    ['[R7-T13][F7-T13] the user is busy for five seconds after the last move of the pointer', () => {
      assert.deepEqual([4900, 5100].map((ms) => isStripBusy({ ...never, pointerMovedAt: T0 }, T0 + ms)), [true, false])
    }],
    ['[R7-T14][F7-T14] the keyboard focus alone makes the user busy', () => {
      assert.deepEqual([true, false].map((hasFocus) => isStripBusy({ ...never, hasFocus }, T0)), [true, false])
    }],
    ['[R7-T15][F7-T15] the open menu of a bot alone makes the user busy', () => {
      assert.deepEqual([true, false].map((isMenuOpen) => isStripBusy({ pointerMovedAt: T0 - HOUR, hasFocus: false, isMenuOpen }, T0)), [true, false])
    }],
    ['[R7-T16][F7-T16] without pointer, focus and menu the user is not busy', () => {
      assert.equal(isStripBusy(never, T0), false)
    }]
  ]
}

function markChecks(): Definition[] {
  const cart = aBot({ id: 'cart', name: 'Cart bot', job: 'factory', look: 'waiting', need: 'permission' })
  const inWindow = { ...cart, inOtherWindow: true } as const
  return [
    ['[R7-T17][F7-T17] the label says that a bot is open in its own window', () => {
      assert.equal(stripLabel(inWindow), 'Cart bot, Factory bot, waiting for you: permission, open in its own window')
    }],
    ['[R7-T18][F7-T18] the label of other bots says nothing about a window', () => {
      assert.equal(stripLabel(cart), 'Cart bot, Factory bot, waiting for you: permission')
    }],
    ['[R7-T19][F7-T19] open here and in another window has the mark of here and both words', () => {
      assert.deepEqual([stripMark(inWindow, 'cart'), stripMark(cart, 'cart'), stripMark(inWindow, 'stock'), stripMark(cart, null)],
        ['here', 'here', 'elsewhere', null])
      assert.ok(stripLabel(inWindow).endsWith(', open in its own window'))
    }],
    ['a shell says that it waits for you, and nothing more while it does not', () => {
      const shell = aShell('shell', 7, { name: 'Shell', need: null })
      assert.deepEqual([stripLabel({ ...shell, look: 'waiting' }), stripLabel({ ...shell, ...working })], ['Shell, waiting for you', 'Shell'])
    }],
    ['a shell has the words about its window too', () => {
      assert.deepEqual([stripLabel({ ...FOUR[0], name: 'Shell' }), stripLabel({ ...FOUR[0], name: 'Shell', inOtherWindow: true })], ['Shell', 'Shell, open in its own window'])
    }]
  ]
}

const HELD = IDS[0]

/** A workbench and what a check opens beside it. */
class Windows {
  readonly workbench = new HandWindow()
  readonly popOut = new HandWindow()
  readonly lab: Lab

  constructor(account: ThrowawayAccount, options: ConstructorParameters<typeof Lab>[1] = {}) {
    this.lab = new Lab(account, { workbench: this.workbench.contents, ...options })
  }

  open(window: HandWindow, over: Parameters<typeof openView>[1] = {}): Promise<OpenView> {
    return openView(this.lab, { id: HELD, window, ...over })
  }

  async isMarked(id = HELD): Promise<boolean> {
    const bot = (await this.lab.directory.list()).find((session) => session.id === id)
    assert.ok(bot)
    assert.ok(!('inOtherWindow' in bot) || bot.inOtherWindow === true)
    return 'inOtherWindow' in bot
  }

  /** Lets every change go out, and says how many did. */
  async told(): Promise<number> {
    this.lab.sentAt.length = 0
    await this.lab.clock.advance(5 * SECOND)
    return this.lab.sentAt.length
  }
}

/** Its bot is in the list and has no view yet. */
async function someWindows(account: ThrowawayAccount, options: ConstructorParameters<typeof Lab>[1] = {}): Promise<Windows> {
  const windows = new Windows(account, options)
  windows.lab.bot(HELD)
  await windows.lab.begin()
  await windows.told()
  return windows
}

function otherWindowChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R7-T20][F7-T20] a pop-out makes its session one that is open in another window', async () => {
      const windows = await someWindows(account)
      assert.equal(await windows.isMarked(), false)
      await windows.open(windows.popOut)
      assert.equal(await windows.isMarked(), true)
      assert.ok(await windows.told() > 0)
    }],
    ['[R7-T21][F7-T21] closing the pop-out takes the mark away', async () => {
      const windows = await someWindows(account)
      const view = await windows.open(windows.popOut)
      assert.equal(await windows.isMarked(), true)
      await windows.told()
      view.detach()
      assert.equal(await windows.isMarked(), false)
      assert.ok(await windows.told() > 0)
    }],
    ["[R7-T22][F7-T22] the Wall's own window counts as another window", async () => {
      const windows = await someWindows(account)
      const wall = new HandWindow()
      await windows.open(wall, { key: 'tile', role: 'passive' })
      await windows.open(wall, { key: 'open' })
      assert.equal(await windows.isMarked(), true)
    }],
    ['[R7-T23][F7-T23] a view in the workbench is no other window', async () => {
      const windows = await someWindows(account)
      await windows.open(windows.workbench)
      assert.equal(await windows.isMarked(), false)
    }],
    ['[R7-T24][F7-T24] a tile that only watches is no open bot', async () => {
      const windows = await someWindows(account)
      await windows.open(new HandWindow(), { role: 'passive' })
      assert.equal(await windows.isMarked(), false)
    }],
    ['[R7-T25][F7-T25] sessions of the app and shells have the field too', async () => {
      const app = appSessions([aBot({ id: 'agent', hold: 'app' }), aShell('shell', 9)], { attachView: () => {}, detachView: () => {} })
      const windows = await someWindows(account, { app })
      for (const id of ['agent', 'shell']) {
        assert.equal(await windows.isMarked(id), false, id)
        windows.lab.directory.attachView(id, windows.popOut.contents, 'interactive')
        assert.equal(await windows.isMarked(id), true, id)
        assert.ok(await windows.told() > 0, id)
        windows.lab.directory.detachView(id, windows.popOut.contents)
        assert.equal(await windows.isMarked(id), false, id)
        assert.ok(await windows.told() > 0, id)
      }
    }],
    ['[R7-T26][F7-T26] a minimised pop-out still counts', async () => {
      const windows = await someWindows(account)
      const view = await windows.open(windows.popOut)
      windows.lab.gate.windowSeen(windows.popOut.contents, false)
      await settled()
      assert.equal(view.side.isClosed, true)
      assert.equal(await windows.isMarked(), true)
    }],
    ['[R7-T27][F7-T27] a window that is destroyed takes its mark with it and says so', async () => {
      const windows = await someWindows(account)
      await windows.open(windows.popOut)
      assert.equal(await windows.isMarked(), true)
      await windows.told()
      windows.popOut.destroy()
      assert.equal(await windows.isMarked(), false)
      assert.ok(await windows.told() > 0)
    }],
    ['[R7-T28][F7-T28] of two pop-outs the last one decides', async () => {
      const windows = await someWindows(account)
      const [first, second] = [await windows.open(windows.popOut), await windows.open(new HandWindow())]
      first.detach()
      assert.equal(await windows.isMarked(), true)
      second.detach()
      assert.equal(await windows.isMarked(), false)
    }],
    ['[R7-T29][F7-T29] without a workbench every window is another one', async () => {
      const windows = await someWindows(account, { workbench: null })
      await windows.open(windows.popOut)
      assert.equal(await windows.isMarked(), true)
    }],
    ['[R7-T30][F7-T30] nothing is told when the answer stays the same', async () => {
      const windows = await someWindows(account)
      await windows.open(windows.popOut, { key: 'one' })
      await windows.told()
      const changes: string[] = []
      windows.lab.gate.onOpened = (id) => void changes.push(id)
      const second = await windows.open(windows.popOut, { key: 'two' })
      second.detach()
      assert.deepEqual(changes, [])
      assert.equal(await windows.isMarked(), true)
      windows.popOut.destroy()
      assert.deepEqual(changes, [HELD])
    }],
    ['[R7-T31][F7-T31] a reload of the workbench makes no bot open elsewhere', async () => {
      const windows = await someWindows(account)
      const marks: boolean[] = []
      const before = await windows.open(windows.workbench, { key: 'before' })
      marks.push(await windows.isMarked())
      before.detach()
      marks.push(await windows.isMarked())
      await windows.open(windows.workbench, { key: 'after' })
      marks.push(await windows.isMarked())
      assert.deepEqual(marks, [false, false, false])
    }],
    ['[R7-T32][F7-T32] a view that is refused marks nothing', async () => {
      const windows = await someWindows(account)
      const lost = windows.lab.live()
      windows.lab.put(IDS[1], { ...lost, connection: 'not_connected', helper: null })
      windows.lab.store.readAll()
      assert.equal((await windows.lab.directory.list()).find(({ id }) => id === IDS[1])?.look, 'not-connected')
      assert.throws(() => windows.lab.directory.attachView(IDS[1], windows.popOut.contents, 'interactive', viewArgs('k')), /not connected/)
      assert.equal(await windows.isMarked(IDS[1]), false)
    }]
  ]
}

/** A process of the second account in place of the one in the first. */
function pick({ helper, agent }: Record<string, unknown>): Record<string, unknown> {
  return { helper, agent }
}
