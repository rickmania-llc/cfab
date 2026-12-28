import assert from 'node:assert/strict'
import { InteractiveBackpressureTracker } from '../../src/main/sessions/backpressure'
import { ScrollbackRing } from '../../src/main/sessions/scrollback'
import { SessionSinkManager } from '../../src/main/sessions/sinks'
import type { GateWindow } from '../../src/main/sessions/viewGate'
import { whereText } from '../../src/shared/bots/botText'
import type { SessionViewRole, ViewSeen } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { appSessions, Lab, settled } from './doubles'
import { aBot, SECOND } from './fixtures'
import { HandWindow, type MadeUpHelper } from './madeUpHelper'
import type { Definition } from './runner'
import { aView, openView, viewArgs, type OpenView } from './viewLab'

const ONE = '1111111111111111'
const TWO = '2222222222222222'
const THREE = '3333333333333333'
const SEEN: ViewSeen = { isShown: true, isPageShown: true, isDocumentVisible: true }

function show(view: OpenView, over: Partial<ViewSeen> = {}): void {
  view.lab.directory.show(view.id, view.window.contents, view.key, { ...SEEN, ...over })
}

/** The connections that are still open, by their roles. */
function roles(helper: MadeUpHelper): unknown[] {
  return helper.sides.filter((side) => !side.isClosed).map((side) => side.messages('hello')[0].role)
}

function leaves(view: OpenView): number {
  return view.helper.sides.flatMap((side) => side.messages('leave')).length
}

export function watchingChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R6-T1] a view that types is connected while all four conditions hold', async () => {
      const view = await aView(account)
      show(view)
      view.lab.gate.windowSeen(view.window.contents, true)
      await settled()
      assert.deepEqual(roles(view.helper), ['drive'])
      assert.equal(view.helper.sides.length, 1)
    }],
    ['[R6-T2] each of the four conditions alone lets go of a view that types', async () => {
      const losses: ((view: OpenView) => void)[] = [
        (view) => show(view, { isShown: false }),
        (view) => show(view, { isPageShown: false }),
        (view) => show(view, { isDocumentVisible: false }),
        (view) => view.lab.gate.windowSeen(view.window.contents, false)
      ]
      for (const [index, lose] of losses.entries()) {
        const view = await aView(account)
        lose(view)
        assert.deepEqual([leaves(view), roles(view.helper)], [1, []], String(index))
      }
    }],
    ['[R6-T3] a tile on the screen watches at any size', async () => {
      const view = await aView(account, { role: 'passive' })
      assert.deepEqual(roles(view.helper), ['watch'])
      assert.equal(view.side.messages('hello')[0].any_size, true)
    }],
    ['[R6-T4] a tile that leaves is let go only after two seconds', async () => {
      const view = await aView(account, { role: 'passive' })
      show(view, { isShown: false })
      await view.lab.clock.advance(1900)
      assert.deepEqual([leaves(view), roles(view.helper)], [0, ['watch']])
      await view.lab.clock.advance(100)
      assert.deepEqual([leaves(view), roles(view.helper)], [1, []])
    }],
    ['[R6-T5] a tile that comes back within two seconds keeps its connection', async () => {
      const view = await aView(account, { role: 'passive' })
      show(view, { isShown: false })
      await view.lab.clock.advance(1500)
      show(view)
      await view.lab.clock.advance(5 * SECOND)
      assert.equal(view.helper.sides.flatMap((side) => side.messages('hello')).length, 1)
      assert.equal(leaves(view), 0)
    }],
    ['[R6-T6] a window that comes back gives its views a fresh start', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      const open = await openView(lab, { id: ONE, window })
      const tile = await openView(lab, { id: TWO, window, role: 'passive' })
      const popOut = await openView(lab, { id: THREE })
      lab.gate.windowSeen(window.contents, false)
      await lab.clock.advance(3 * SECOND)
      assert.deepEqual([roles(open.helper), roles(tile.helper), roles(popOut.helper)], [[], [], ['drive']])
      lab.gate.windowSeen(window.contents, true)
      await lab.clock.advance(SECOND)
      assert.deepEqual([roles(open.helper), roles(tile.helper)], [['drive'], ['watch']])
      for (const id of [ONE, TWO]) assert.equal(window.told('opening').filter((each) => each.id === id).length, 2)
      assert.equal(popOut.helper.sides.length, 1)
    }],
    ['[R6-T7] a tile never offers a size, takes control or types', async () => {
      const view = await aView(account, { role: 'passive' })
      const { contents } = view.window
      view.lab.directory.resize(view.id, contents, 100, 30, [1000, 600])
      view.lab.directory.focus(view.id, contents, true)
      view.lab.directory.takeControl(view.id, contents)
      view.type('hello')
      await view.lab.clock.advance(SECOND)
      assert.deepEqual(view.side.heard().map((each) => each.message?.t ?? each.type), ['hello'])
    }],
    ['[R6-T8] the view that types takes the place of a tile in the same window', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      const tile = await openView(lab, { id: ONE, window, role: 'passive', key: 'k1' })
      const [first] = tile.helper.sides
      await openView(lab, { id: ONE, window, key: 'k2' })
      assert.equal(first.isClosed, true)
      assert.deepEqual(roles(tile.helper), ['drive'])
    }],
    ['[R6-T9] a tile does not take the place of a view that types', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      const open = await openView(lab, { id: ONE, window, key: 'k1' })
      await openView(lab, { id: ONE, window, role: 'passive', key: 'k2' })
      assert.deepEqual([open.helper.sides.length, roles(open.helper)], [1, ['drive']])
    }],
    ['[R6-T10] a late clean-up with an old key does not close the newer view', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      await openView(lab, { id: ONE, window, role: 'passive', key: 'k1' })
      const open = await openView(lab, { id: ONE, window, key: 'k2' })
      open.detach('k1')
      assert.deepEqual(roles(open.helper), ['drive'])
      open.detach('k2')
      assert.deepEqual(roles(open.helper), [])
    }],
    ['[R6-T11] views of one bot in two windows do not touch each other', async () => {
      const lab = await new Lab(account).begin()
      const open = await openView(lab, { id: ONE })
      await openView(lab, { id: ONE, role: 'passive' })
      assert.deepEqual(roles(open.helper), ['drive', 'watch'])
    }],
    ['[R6-T12] the same rule holds for bots the app holds itself', async () => {
      const attached = new Map<GateWindow, SessionViewRole>()
      const got: string[] = []
      const app = appSessions([aBot({ id: 'app-1', hold: 'app' })], {
        // As the registry does it: a second view of one window is passed over.
        attachView: (_id, contents, role) => { if (!attached.has(contents)) attached.set(contents, role) },
        detachView: (_id, contents) => void attached.delete(contents),
        write: (_id, contents, text) => {
          assert.equal(attached.get(contents), 'interactive')
          got.push(text)
        }
      })
      const lab = await new Lab(account, { app }).begin()
      const { contents } = new HandWindow()
      lab.directory.attachView('app-1', contents, 'passive', viewArgs('k1'))
      lab.directory.attachView('app-1', contents, 'interactive', viewArgs('k2'))
      lab.directory.write('app-1', contents, 'hello')
      assert.deepEqual(got, ['hello'])
    }],
    ['a bot of the app that gets back to an earlier view tells it to take its replay again', async () => {
      const app = appSessions([aBot({ id: 'app-1', hold: 'app' })], { attachView: () => {}, detachView: () => {} })
      const lab = await new Lab(account, { app }).begin()
      const window = new HandWindow()
      lab.directory.attachView('app-1', window.contents, 'interactive', viewArgs('open'))
      lab.directory.attachView('app-1', window.contents, 'interactive', viewArgs('newer'))
      assert.deepEqual(window.told('opening'), [])
      lab.directory.detachView('app-1', window.contents, 'newer')
      assert.deepEqual(window.told('opening').map(({ id }) => id), ['app-1'])
    }],
    ['what is typed goes to the view that is joined, not to a newer one that is hidden', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      const open = await openView(lab, { id: ONE, key: 'open', window })
      const newer = await openView(lab, { id: ONE, key: 'newer', window })
      show(newer, { isPageShown: false })
      await settled()
      open.type('a')
      await settled()
      assert.deepEqual(open.side.heard().filter(({ type }) => type === 'K').map(({ data }) => data.toString()), ['a'])
    }],
    ['the size of a hidden view is kept for it and not given to the one that is joined', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      const open = await openView(lab, { id: ONE, key: 'open', window })
      const newer = await openView(lab, { id: ONE, key: 'newer', window })
      lab.directory.resize(ONE, window.contents, 90, 20, [900, 400], 'open')
      await settled()
      assert.deepEqual(newer.side.messages('size'), [])
      newer.detach()
      await settled()
      const { cols, rows } = open.side.messages('hello')[0]
      assert.deepEqual([cols, rows], [90, 20])
    }],
    ['a tile says what the terminals of the app can do', async () => {
      const view = await aView(account, { role: 'passive' })
      assert.deepEqual(view.side.messages('hello')[0].facts, viewArgs('').facts)
    }],
    ['a bot is open in this app while a view that types shows it', async () => {
      const lab = await new Lab(account).begin()
      const where = async (): Promise<string> => whereText((await lab.directory.list())[0])
      const tile = await openView(lab, { id: ONE, key: 'tile', role: 'passive' })
      assert.equal(await where(), 'not open anywhere')
      const open = await openView(lab, { id: ONE, key: 'open' })
      assert.equal(await where(), 'open in this app')
      show(open, { isShown: false })
      assert.equal(await where(), 'not open anywhere')
      tile.detach()
    }],
    ['[R20-T5] tiles are not connected while their page is not the one shown', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      const tiles: OpenView[] = []
      for (const id of [ONE, TWO]) tiles.push(await openView(lab, { id, key: `tile-${id}`, role: 'passive', window }))
      for (const tile of tiles) show(tile, { isPageShown: false })
      await lab.clock.advance(1.9 * SECOND)
      assert.deepEqual(tiles.map(leaves), [0, 0])
      await lab.clock.advance(1.1 * SECOND)
      assert.deepEqual(tiles.map(leaves), [1, 1])
      for (const tile of tiles) show(tile)
      await settled()
      assert.deepEqual(tiles.map(({ helper }) => roles(helper)), [['watch'], ['watch']])
    }],
    ['[R20-T6] a bot of the app that is open at full size can be typed in beside its tile', async () => {
      const attached = new Map<GateWindow, SessionViewRole>()
      const got: string[] = []
      const app = appSessions([aBot({ id: 'app-1', hold: 'app' })], {
        attachView: (_id, contents, role) => { if (!attached.has(contents)) attached.set(contents, role) },
        detachView: (_id, contents) => void attached.delete(contents),
        write: (_id, contents, text) => { if (attached.get(contents) === 'interactive') got.push(text) }
      })
      const lab = await new Lab(account, { app }).begin()
      const { contents } = new HandWindow()
      lab.directory.attachView('app-1', contents, 'passive', viewArgs('tile'))
      lab.directory.attachView('app-1', contents, 'interactive', viewArgs('open'))
      lab.directory.write('app-1', contents, 'a')
      assert.deepEqual(got, ['a'])
    }],
    ['[R20-T7] the tile of an open bot leaves its window to the bigger view', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      const tile = await openView(lab, { id: ONE, key: 'tile', role: 'passive', window })
      await openView(lab, { id: ONE, key: 'newer', window })
      assert.deepEqual(roles(tile.helper), ['drive'])
    }],
    ['[R6-T13] a tile gets its next piece only after it drew the last one', async () => {
      const view = await aView(account, { role: 'passive' })
      const sent: string[] = []
      for (let turn = 0; turn < 20; turn += 1) {
        sent.push(`<${turn}>`)
        view.side.output(`<${turn}>`)
        await view.lab.clock.advance(50)
        if (turn === 5) assert.equal(view.window.pieces().length, 1)
      }
      const [first, ...others] = view.window.pieces()
      assert.deepEqual(others, [])
      view.drawn(first.length)
      await view.lab.clock.advance(300)
      assert.deepEqual(view.window.pieces(), [first, sent.join('').slice(first.length)])
    }],
    ['[R6-T14] a tile that draws nothing stops the reading at 512 KiB', async () => {
      const view = await aView(account, { role: 'passive' })
      for (let kib = 1; kib <= 600; kib += 1) {
        view.side.output('x'.repeat(1024))
        assert.equal(view.side.isPaused, kib >= 512, String(kib))
      }
    }],
    ['[R6-T15] a tile never holds back an agent the app holds', async () => {
      let pauses = 0
      const tracker = new InteractiveBackpressureTracker({ onPause: () => { pauses += 1 }, onResume: () => {} })
      const window = new HandWindow()
      const sinks = new SessionSinkManager('app-1', { onInteractiveFlush: (viewId, bytes) => tracker.recordSent(viewId, bytes) })
      sinks.attach(window.contents, 'passive')
      sinks.consumeReplay(window.id)
      sinks.broadcastData(Buffer.alloc(200_000))
      await new Promise((resolve) => setTimeout(resolve, 350))
      sinks.detachAll()
      assert.equal(window.pieces().join('').length, 200_000)
      assert.equal(pauses, 0)
    }],
    ['the end of a session reaches a view after its last output', () => {
      const window = new HandWindow()
      const sinks = new SessionSinkManager('app-1')
      sinks.attach(window.contents, 'interactive')
      sinks.consumeReplay(window.id)
      sinks.broadcastData(Buffer.from('exit'))
      sinks.broadcastState({ id: 'app-1', state: 'exited', meta: { exitCode: 0 } })
      sinks.detachAll()
      assert.deepEqual(window.sent.map(({ channel }) => channel), ['session:data', 'session:state'])
    }],
    ['the kept output of an agent the app holds says its sizes and what a typing view has answered', () => {
      const ring = new ScrollbackRing(12)
      const window = new HandWindow()
      const sinks = new SessionSinkManager('app-1', { snapshotRing: () => ring.pieces(), onAnswered: () => ring.markAnswered() })
      const read = (text: string, rows: number): void => {
        ring.append(Buffer.from(text), 80, rows)
        sinks.broadcastData(Buffer.from(text))
      }
      const replay = (role: SessionViewRole): unknown[] => {
        sinks.attach(window.contents, role)
        const pieces = sinks.consumeReplay(window.id) ?? []
        sinks.detach(window.id)
        return pieces.map(({ bytes, rows, isAnswered }) => [Buffer.from(bytes).toString(), rows, isAnswered])
      }
      read('first', 24)
      assert.deepEqual(replay('passive'), [['first', 24, false]])
      assert.deepEqual(replay('interactive'), [['first', 24, false]])
      read('asks', 24)
      read('wide', 40)
      assert.deepEqual(replay('interactive'), [['irst', 24, true], ['asks', 24, false], ['wide', 40, false]])
      assert.deepEqual(replay('interactive'), [['irst' + 'asks', 24, true], ['wide', 40, true]])
    }],
    ['[R6-T16] showing and hiding in quick succession leaves the last state', async () => {
      const lab = new Lab(account)
      const helper = lab.bot(ONE)
      await lab.begin()
      const window = new HandWindow()
      lab.directory.attachView(ONE, window.contents, 'interactive', viewArgs('k1'))
      for (const isShown of [false, true, false]) lab.directory.show(ONE, window.contents, 'k1', { ...SEEN, isShown })
      await lab.clock.advance(SECOND)
      assert.deepEqual(roles(helper), [])
      assert.deepEqual(window.told(), [])
    }],
    ['[R6-T17] a view that is hidden while its connection is tried again is not connected later', async () => {
      const view = await aView(account)
      view.helper.takes = false
      view.side.breakOff()
      await view.lab.clock.advance(500)
      assert.equal(view.helper.sides.length, 2)
      view.lab.gate.windowSeen(view.window.contents, false)
      await view.lab.clock.advance(20 * SECOND)
      assert.equal(view.helper.sides.length, 2)
      view.helper.takes = true
      view.lab.gate.windowSeen(view.window.contents, true)
      await settled()
      assert.deepEqual(roles(view.helper).slice(-1), ['drive'])
    }],
    ['[R6-T18] a window that is destroyed takes its connections with it', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      const views = [
        await openView(lab, { id: ONE, window }),
        await openView(lab, { id: TWO, window, role: 'passive' }),
        await openView(lab, { id: THREE, window, role: 'passive' })
      ]
      for (const view of views) view.side.output('before')
      const before = window.sent.length
      window.destroy()
      for (const view of views) view.side.output('after')
      await lab.clock.advance(5 * SECOND)
      assert.deepEqual(views.flatMap((view) => roles(view.helper)), [])
      assert.equal(window.sent.length, before)
    }]
  ]
}
