import assert from 'node:assert/strict'
import { chmodSync, existsSync, readdirSync, readFileSync } from 'node:fs'
import { basename, join } from 'node:path'
import { unreadableText } from '../../src/shared/bots/botText'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, settled } from './doubles'
import { DESKTOP_ROOT, HOUR, SECOND, SID, stamp, T0, writeProcess } from './fixtures'
import type { Definition } from './runner'
import { openView } from './viewLab'

const [ONE, TWO, THREE, FOUR] = ['1', '2', '3', '4'].map((digit) => digit.repeat(16))
const RENDERER = join(DESKTOP_ROOT, 'src/renderer')

const GONE = [
  'agents/AgentsNavigator.tsx', 'agents/QuickActionButton.tsx', 'agents/SessionRow.tsx', 'agents/agents.css',
  'terminal/useKillSessionConfirm.tsx', 'terminal/sessionLabel.ts', 'terminal/CommandCenterButton.tsx', 'command-center/CCHeader.tsx',
  'planning/AttachedSessionsStrip.tsx', 'hooks/useTerminal.ts'
]

const sources = (folder: string, kinds: RegExp): [string, string][] =>
  readdirSync(folder, { recursive: true, encoding: 'utf8' }).filter((name) => kinds.test(name)).map((name) => [name, readFileSync(join(folder, name), 'utf8')])

const shown = async (lab: Lab): Promise<unknown[]> =>
  (await lab.directory.list()).map(({ id, name, place, look, need, hold }) => ({ id, name, place, look, need, hold }))

export function afterRestartChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R10-T1] a new start of the app has the same bots with the same names, places and looks', async () => {
      const lab = new Lab(account)
      const since = stamp(T0)
      lab.bot(ONE, { type: 'factory', status: { state: 'working', kind: null, source: 'hook', since } })
      lab.bot(TWO, { type: 'planner', status: { state: 'idle', kind: null, source: 'hook', since }, started_at: stamp(T0 - HOUR) })
      lab.put(THREE, { ...lab.live(), connection: 'not_connected', helper: null, started_at: stamp(T0 - 2 * HOUR) })
      lab.put(FOUR, { status: { state: 'ended', since }, ended: { at: since, how: 'unexpected', cause: 'crash', exit_code: 1, signal: null } })
      await lab.begin()
      await lab.directory.rest([TWO])
      await lab.directory.dismiss([FOUR])
      const before = await shown(lab)
      assert.deepEqual(before.map((each) => (each as { id: string }).id).sort(), [ONE, TWO, THREE])
      lab.directory.stop()

      const next = await new Lab(account, { after: lab }).begin()
      assert.deepEqual(await shown(next), before)
      assert.deepEqual((await next.directory.listEnded()).map(({ id }) => id), [FOUR])
    }],
    ['[R10-T2] nothing opens by itself', async () => {
      const lab = new Lab(account, { looksForInput: true })
      const helpers = [ONE, TWO, THREE].map((id) => lab.bot(id))
      await lab.begin()
      for (let second = 0; second < 10; second++) {
        await lab.clock.advance(SECOND)
        await settled()
      }
      assert.equal((await lab.directory.list()).length, 3)
      const roles = helpers.flatMap(({ sides }) => sides.flatMap((side) => side.messages('hello').map(({ role }) => role)))
      assert.deepEqual(roles.filter((role) => role === 'drive' || role === 'watch'), [])
    }],
    ['[R10-T3] a crash of the app ends no held bot', async () => {
      const view = await openView(await new Lab(account).begin())
      const { side, helper, lab } = view
      side.breakOff()
      assert.deepEqual(side.messages('end'), [])
      assert.deepEqual(side.messages('leave'), [])

      const next = await new Lab(account, { after: lab }).begin()
      assert.deepEqual((await next.directory.list()).map(({ id, hold }) => [id, hold]), [[SID, 'helper']])
      const again = await openView(next)
      assert.notEqual(again.side, side)
      assert.equal(again.side.messages('hello').at(-1)?.role, 'drive')
      assert.deepEqual(helper.sides.flatMap((each) => each.messages('end')), [])
    }],
    ['the page of the bots says what could not be read and what memory a bot holds', async () => {
      const lab = new Lab(account)
      lab.bot(ONE, { agent: { name: 'claude', pid: 70, start: 70, boot: 'boot-a' } })
      writeProcess(lab.proc, { pid: 70, start: 70, memoryKb: 100 })
      lab.put(TWO, '{oops')
      await lab.begin()
      assert.deepEqual(await lab.directory.memory(), { [ONE]: 100 * 1024 })
      assert.deepEqual(lab.directory.pageNotes(), { top: null, bottom: unreadableText(1) })
      chmodSync(lab.records, 0o755)
      lab.store.readAll()
      assert.match(lab.directory.pageNotes().bottom ?? '', /^The session records are not read: /)
      chmodSync(lab.records, 0o700)
    }],
    ['[R10-T4] what was replaced is gone', () => {
      assert.deepEqual(GONE.filter((name) => existsSync(join(RENDERER, name))), [])
      const names = GONE.map((name) => basename(name).replace(/\.tsx?$/, '')).join('|').replace('agents.css', 'agents\\.css')
      const imported = new RegExp(`(?:from|import)\\s*\\(?\\s*'[^']*/(?:${names})'`)
      const found = sources(join(DESKTOP_ROOT, 'src'), /\.tsx?$/).filter(([, text]) => imported.test(text)).map(([name]) => name)
      assert.deepEqual(found, [])
    }],
    ['[R10-T5] no screen says Command Center', () => {
      const files = sources(RENDERER, /\.(tsx?|css|html)$/)
      assert.ok(files.length > 100)
      assert.deepEqual(files.filter(([, text]) => /Command Center/i.test(text)).map(([name]) => name), [])
    }],
    ['[R10-T6] the README of the desktop no longer says that sessions end with the app', () => {
      const text = readFileSync(join(DESKTOP_ROOT, 'README.md'), 'utf8').replace(/\s+/g, ' ')
      assert.doesNotMatch(text, /Terminal sessions end when the app quits/)
      assert.match(text, /held sessions? keeps? running when the app quits/i)
      assert.match(text, /npm run harness:sessions/)
      assert.match(text, /npm run harness:bots/)
    }]
  ]
}
