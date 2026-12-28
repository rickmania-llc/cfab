import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { BAR_WORDS } from '../../src/shared/bots/botText'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, settled } from './doubles'
import { DESKTOP_ROOT, SECOND, SID } from './fixtures'
import { HandWindow } from './madeUpHelper'
import type { Definition } from './runner'
import { withStarts } from './startLab'
import { openView } from './viewLab'

export function closingChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R7-T1] closing a view of a held bot only lets go', async () => {
      const lab = await new Lab(account).begin()
      const looks = async (): Promise<string[][]> => (await lab.directory.list()).map(({ id, look }) => [id, look])
      const [popOut, workbench, wall] = [new HandWindow(), new HandWindow(), new HandWindow()]
      for (const [index, [window, close]] of ([
        [workbench, 'detach'], [wall, 'detach'], [popOut, 'window']
      ] as const).entries()) {
        const view = await openView(lab, { window, key: `k${index}` })
        const before = await looks()
        assert.deepEqual(before, [[SID, 'waiting']])
        if (close === 'detach') view.detach()
        else window.destroy()
        await settled()
        assert.equal(view.helper.sides.length, index + 1)
        assert.equal(view.side.messages('leave').length, 1)
        assert.equal(view.side.isClosed, true)
        assert.deepEqual(await looks(), before)
      }
    }],
    ['[R7-T2] closing a view ends nothing', () => {
      const calls: string[][] = []
      const endSessions = async (ids: string[]): Promise<null> => {
        calls.push(ids)
        return null
      }
      return withStarts(account, { lab: { endSessions } }, async (start) => {
        const shell = await start.lab.directory.spawn({ agentType: 'shell', cwd: start.lab.root })
        const window = new HandWindow()
        start.lab.directory.attachView(shell.id, window.contents, 'interactive')
        const bot = await openView(start.lab)
        start.lab.directory.detachView(shell.id, window.contents)
        bot.detach()
        await settled()
        assert.deepEqual(bot.side.messages('end'), [])
        assert.deepEqual([calls, start.terminal.signals, start.terminal.isClosed], [[], [], false])
      })
    }],
    ['[R7-T3] the words for closing and for ending are apart', () => {
      assert.deepEqual(BAR_WORDS, { back: 'Back', backTitle: 'Back to the page (Shift+Esc). The session keeps running.', popOut: 'Pop out', end: 'End' })
    }],
    ['[R7-T4] no screen says Kill or Minimize or shows a skull', () => {
      const folder = join(DESKTOP_ROOT, 'src/renderer')
      const files = readdirSync(folder, { recursive: true, encoding: 'utf8' }).filter((name) => /\.(tsx?|css|html)$/.test(name))
      assert.ok(files.length > 100)
      const found = files.filter((name) => /Kill session|Minimize terminal|Skull/.test(readFileSync(join(folder, name), 'utf8')))
      assert.deepEqual(found, [])
    }],
    ['[R7-T5] closing a view whose connection is already lost is no error', async () => {
      const view = await openView(await new Lab(account).begin())
      view.helper.takes = false
      view.side.breakOff()
      await view.lab.clock.advance(10 * SECOND)
      assert.equal(view.window.told('lost').length, 1)
      const tried = view.helper.sides.length
      view.detach()
      view.detach()
      await view.lab.clock.advance(10 * SECOND)
      assert.equal(view.helper.sides.length, tried)
    }]
  ]
}
