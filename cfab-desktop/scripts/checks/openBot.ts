import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { placeOfClick } from '../../src/shared/bots/botStatus'
import { BAR_WORDS } from '../../src/shared/bots/botText'
import { botMenu } from '../../src/shared/bots/crew'
import { isAppShortcut, openViewAfter, takesKeyForBack, type Above, type OpenView as OpenBot, type OpenViewEvent } from '../../src/shared/bots/openView'
import { isUsableLayout, withoutOldNames } from '../../src/shared/savedLayout'
import type { SessionInfo, WorkbenchSessionState } from '../../src/shared/ipc'
import standardLayout from '../../src/renderer/workbench/standardLayout.json'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, settled } from './doubles'
import { aBot, DESKTOP_ROOT, SECOND } from './fixtures'
import { HandWindow, type MadeUpHelper } from './madeUpHelper'
import type { Definition } from './runner'
import { openView, type OpenView } from './viewLab'

const NONE: OpenBot = { id: null }
const A: OpenBot = { id: 'a' }
const LOST = aBot({ look: 'not-connected', hold: 'none', state: 'not-connected' })
const STOPPED = aBot({ look: 'stopped', need: 'stopped-unexpectedly', state: 'exited' })
const KNOWN = ['planning-board', 'feature-detail', 'run-monitor', 'code-viewer', 'planning-navigator', 'bots']

const after = (view: OpenBot, event: OpenViewEvent): string | null => openViewAfter(view, event).id
const labels = (bot: SessionInfo): string[] => botMenu(bot).map(({ label }) => label)
const above = (over: Partial<Above> = {}): Above => ({ dialog: false, menu: false, palette: false, ...over })
const isUsable = (layout: unknown): boolean => isUsableLayout(layout, (name) => KNOWN.includes(name))

type Json = Record<string, unknown>
const tab = (id: string, panelType: string): Json => ({ id, panelType, params: {}, title: id })
const TABS = {
  planning: [tab('planning-board', 'planning-board'), tab('cart-sync', 'feature-detail')],
  factory: [tab('run-1', 'run-monitor')],
  code: [tab('cart.ts', 'code-viewer'), tab('stock.ts', 'code-viewer')]
}

function aLayout(over: Json = {}): Json {
  const section = (tabs: Json[] = []): Json => ({ tabs, activeId: null })
  return {
    dock: { panels: { 'planning-board': { id: 'planning-board', contentComponent: 'planning-board', title: 'Planning Board', params: {} } } },
    activeUniverse: 'planning',
    universes: { knowledge: section(), planning: section(TABS.planning), factory: section(TABS.factory), agents: section(), code: section(TABS.code) },
    rightRail: { activityExpanded: true, activityWidth: 300 },
    ...over
  }
}

const sourcesOf = (folder: string): { name: string; text: string }[] =>
  readdirSync(join(DESKTOP_ROOT, folder), { recursive: true, encoding: 'utf8' }).filter((name) => /\.(tsx?|css|html)$/.test(name))
    .map((name) => ({ name, text: readFileSync(join(DESKTOP_ROOT, folder, name), 'utf8') }))

export function openBotChecks(): Definition[] {
  return [
    ['[R6-T1][F6-T1] opening shows the bot', () => {
      assert.equal(after(NONE, { what: 'open', id: 'a' }), 'a')
    }],
    ['[R6-T2][F6-T2] opening another bot takes the place of the first', () => {
      assert.equal(after(A, { what: 'open', id: 'b' }), 'b')
    }],
    ['[R6-T3][F6-T3] opening the open bot again keeps it open', () => {
      assert.equal(after(A, { what: 'open', id: 'a' }), 'a')
    }],
    ['[R6-T4][F6-T4] a bot that is not in the list yet opens by its ID alone', () => {
      assert.equal(after(NONE, { what: 'open', id: 'z' }), 'z')
    }],
    ['[R6-T5][F6-T5] a click on the face of the open bot goes back', () => {
      assert.equal(after(A, { what: 'face', id: 'a' }), null)
    }],
    ['[R6-T6][F6-T6] a click on another face opens that bot', () => {
      assert.deepEqual([A, NONE].map((view) => after(view, { what: 'face', id: 'b' })), ['b', 'b'])
    }],
    ['[R6-T7][F6-T7] going back closes the view', () => {
      assert.equal(after(A, { what: 'back' }), null)
    }],
    ['[R6-T8][F6-T8] a page the user opens closes the view', () => {
      assert.equal(after(A, { what: 'page', by: 'user' }), null)
    }],
    ['[R6-T9][F6-T9] a page the app opens leaves the view', () => {
      assert.equal(after(A, { what: 'page', by: 'app' }), 'a')
    }],
    ['[R6-T10][F6-T10] the end, the removal and the pop-out of the open bot close the view', () => {
      for (const what of ['ended', 'removed', 'popped-out'] as const) assert.equal(after(A, { what, id: 'a' }), null, what)
    }],
    ['[R6-T11][F6-T11] the end, the removal and the pop-out of another bot change nothing', () => {
      for (const what of ['ended', 'removed', 'popped-out'] as const) assert.equal(after(A, { what, id: 'b' }), 'a', what)
    }],
    ['[R6-T12][F6-T12] a restart shows the bot under its new ID', () => {
      assert.equal(after(A, { what: 'replaced', id: 'a', next: 'a2' }), 'a2')
    }],
    ['[R6-T13][F6-T13] a restart of another bot changes nothing', () => {
      assert.deepEqual([A, NONE].map((view) => after(view, { what: 'replaced', id: 'b', next: 'b2' })), ['a', null])
    }],
    ['[R6-T14][F6-T14] with nothing open only an opening or a face opens something', () => {
      const events: OpenViewEvent[] = [
        { what: 'back' }, { what: 'page', by: 'user' }, { what: 'page', by: 'app' }, { what: 'ended', id: 'a' }, { what: 'removed', id: 'a' },
        { what: 'popped-out', id: 'a' }, { what: 'replaced', id: 'a', next: 'a2' }
      ]
      for (const event of events) assert.equal(after(NONE, event), null, event.what)
    }],
    ['[R6-T15][F6-T15] an event does not change the view it was given', () => {
      const view = Object.freeze({ id: 'a' })
      for (const event of [{ what: 'open', id: 'b' }, { what: 'back' }] as const) {
        assert.notEqual(after(view, event), 'a')
        assert.deepEqual(view, { id: 'a' })
      }
    }],
    ['[R6-T16][F6-T16] Shift+Esc goes back', () => {
      assert.equal(takesKeyForBack({ key: 'Escape', shiftKey: true }, above()), true)
      assert.equal(takesKeyForBack({ key: 'a', shiftKey: true }, above()), false)
    }],
    ['[R6-T17][F6-T17] Esc alone belongs to the agent', () => {
      for (const over of [above(), above({ dialog: true })]) assert.equal(takesKeyForBack({ key: 'Escape', shiftKey: false }, over), false)
    }],
    ['[R6-T18][F6-T18] Shift+Esc is left to a dialog, a menu and the palette', () => {
      for (const what of ['dialog', 'menu', 'palette']) assert.equal(takesKeyForBack({ key: 'Escape', shiftKey: true }, above({ [what]: true })), false, what)
    }],
    ['a shortcut of the app gets out of a chip, and what the card around it acts on does not', () => {
      const key = (name: string, over: object = {}): object => ({ key: name, ctrlKey: false, metaKey: false, ...over })
      for (const event of [key('P', { ctrlKey: true }), key('p', { metaKey: true })]) assert.equal(isAppShortcut(event), true)
      for (const event of [key('Enter'), key(' '), key('ArrowDown'), key('Escape'), key('Enter', { ctrlKey: true }), key(' ', { ctrlKey: true })]) assert.equal(isAppShortcut(event), false)
      assert.equal(isAppShortcut({ ctrlKey: true, metaKey: false }), false, 'a click')
    }],
    ['[R6-T19][F6-T19] the menu of a running bot no longer leads to the Wall', () => {
      const link = { kind: 'feature', epic: 'checkout-v2', feature: 'cart-sync', title: 'Cart sync', epicTitle: 'Checkout v2', here: true, inBranch: true } as const
      assert.deepEqual(labels(aBot({ job: 'planner', link, look: 'waiting', need: 'stopped-turn' })),
        ['Open', 'Pop out', 'Go to its work', 'Change its work', 'Rename', 'Set to resting', 'End'])
    }],
    ['[R6-T20][F6-T20] a bot that cannot be shown is not offered to be opened', () => {
      for (const bot of [LOST, STOPPED]) assert.deepEqual(labels(bot).filter((label) => label === 'Open' || label === 'Pop out'), [])
    }],
    ['[R6-T21][F6-T21] the bar of an open bot has the agreed words', () => {
      const { back, backTitle, end } = BAR_WORDS
      assert.deepEqual([back, backTitle, end], ['Back', 'Back to the page (Shift+Esc). The session keeps running.', 'End'])
    }],
    ['[R6-T22][F6-T22] the words of the old places are gone from the screens', () => {
      const files = [...sourcesOf('src/renderer'), ...sourcesOf('src/shared')]
      assert.ok(files.length > 150)
      const old = /Open on the Wall|Show below|Close \(Esc\)|Hide\. The session keeps running\.|Open below|(['"`>])Zoomed['"`<]/
      assert.deepEqual(files.filter(({ text }) => old.test(text)).map(({ name }) => name), [])
    }],
    ['[R6-T23][F6-T23] a click on a face leads to the terminal or to Crew', () => {
      const endedHere = aBot({ look: 'ended', state: 'exited', hold: 'app' })
      assert.deepEqual([aBot({ look: 'resting' }), endedHere, LOST, STOPPED].map(placeOfClick), ['open', 'open', 'crew', 'crew'])
    }],
    ['[R6-T24][F6-T24] a layout of 1.1.0 is accepted with all its tabs', () => {
      const taken = withoutOldNames(aLayout({ drawer: { height: 220 } }))
      assert.ok(isUsable(taken))
      const { planning, factory, code } = (taken as WorkbenchSessionState).universes
      assert.deepEqual({ planning: planning.tabs, factory: factory.tabs, code: code.tabs }, TABS)
    }],
    ['[R6-T25][F6-T25] a layout without a drawer is accepted', () => {
      assert.equal(isUsable(aLayout()), true)
    }],
    ['[R6-T26][F6-T26] a broken drawer does not matter any more', () => {
      for (const drawer of [null, 5, {}, { height: 'x' }]) assert.equal(isUsable(aLayout({ drawer })), true, JSON.stringify(drawer))
    }],
    ['[R6-T27][F6-T27] a layout that is broken elsewhere is still refused', () => {
      const unknown = { planning: { tabs: [tab('x', 'nobody-knows')], activeId: null } }
      assert.equal(isUsable(aLayout({ rightRail: undefined })), false)
      assert.equal(isUsable(aLayout({ universes: { ...(aLayout().universes as Json), ...unknown } })), false)
    }],
    ['[R6-T28][F6-T28] a layout is written without a drawer', () => {
      assert.equal('drawer' in standardLayout, false)
      assert.equal(isUsableLayout(standardLayout, () => true), true)
      const written = readFileSync(join(DESKTOP_ROOT, 'src/renderer/workbench/layoutPersistence.ts'), 'utf8')
      const fields = readFileSync(join(DESKTOP_ROOT, 'src/shared/ipc.ts'), 'utf8').match(/interface WorkbenchSessionState \{[^}]*\}[^}]*\}/)?.[0] ?? ''
      assert.ok(fields.includes('rightRail'))
      assert.deepEqual([/drawer/i.test(written), /drawer/i.test(fields)], [false, false])
    }]
  ]
}

const ONE = '1111111111111111'
const TWO = '2222222222222222'
const roles = (helper: MadeUpHelper): unknown[] => helper.sides.filter((side) => !side.isClosed).map((side) => side.messages('hello')[0].role)

/** The Wall of a window with a tile of the second bot, covered by the first. */
async function aCoveredWall(account: ThrowawayAccount): Promise<{ lab: Lab; tile: OpenView; open: OpenView; showPage: (isPageShown: boolean) => void }> {
  const lab = await new Lab(account).begin()
  const window = new HandWindow()
  const tile = await openView(lab, { id: TWO, key: 'tile', role: 'passive', window })
  const open = await openView(lab, { id: ONE, key: 'open', window })
  const showPage = (isPageShown: boolean): void => lab.directory.show(TWO, window.contents, 'tile', { isShown: true, isPageShown, isDocumentVisible: true })
  showPage(false)
  return { lab, tile, open, showPage }
}

export function coveredPageChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R6-T29][F6-T29] the tiles below an open bot watch no longer than two seconds', async () => {
      const { lab, tile } = await aCoveredWall(account)
      await lab.clock.advance(1.9 * SECOND)
      assert.deepEqual(roles(tile.helper), ['watch'])
      await lab.clock.advance(0.2 * SECOND)
      assert.deepEqual(roles(tile.helper), [])
    }],
    ['[R6-T30][F6-T30] the tiles watch again after going back', async () => {
      const { lab, tile, open, showPage } = await aCoveredWall(account)
      await lab.clock.advance(3 * SECOND)
      assert.deepEqual(roles(tile.helper), [])
      open.detach()
      showPage(true)
      await settled()
      assert.deepEqual(roles(tile.helper), ['watch'])
    }],
    ['[R6-T31][F6-T31] a covered view offers no size', async () => {
      const lab = await new Lab(account).begin()
      const window = new HandWindow()
      const seen = { isShown: true, isPageShown: false, isDocumentVisible: true }
      const tile = await openView(lab, { id: ONE, key: 'tile', role: 'passive', window, args: { cols: 80, rows: 24, seen } })
      await openView(lab, { id: ONE, key: 'open', window, args: { cols: 160, rows: 50, px: [1600, 1000] } })
      lab.directory.resize(ONE, window.contents, 80, 24, [800, 480], 'tile')
      await lab.clock.advance(5 * SECOND)
      const { sides } = tile.helper
      const joined = sides.filter((side) => side.messages('hello')[0].role === 'drive').map((side) => side.messages('hello')[0])
      assert.deepEqual(joined.map(({ cols, rows }) => [cols, rows]), [[160, 50]])
      assert.deepEqual(sides.flatMap((side) => side.messages('size')), [])
      assert.deepEqual(sides.filter((side) => side.messages('hello')[0].role !== 'drive').map((side) => side.messages('hello')[0].any_size).filter((any) => any !== true), [])
    }]
  ]
}
