import assert from 'node:assert/strict'
import { join } from 'node:path'
import { SESSIONS_ARE_OFF, whereHeld } from '../../src/shared/bots/botText'
import { countBots } from '../../src/shared/bots/crew'
import type { SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { settled } from './doubles'
import { a_link, SECOND, SID, stamp, T0, writeProcess } from './fixtures'
import { HandWindow, MadeUpHelper } from './madeUpHelper'
import type { Definition } from './runner'
import { putFile, removeFile, STOCK_ALERTS, withStarts, type StartLab, type StartOptions } from './startLab'
import { viewArgs } from './viewLab'

const offFile = (root: string): string => join(root, 'c/cfab/sessions.off')
const OFF: StartOptions = { prepare: (_, root) => putFile(offFile(root)) }
const CLOSED = { ended: { at: stamp(T0), how: 'ended', cause: 'exit', exit_code: 0, signal: null } }

/** An agent that the app started itself, in the process 700 that began at 1000. */
async function fallbackPlanner(start: StartLab): Promise<SessionInfo> {
  start.nextPid = 700
  const commit = await start.start({ attachment: STOCK_ALERTS })
  writeProcess(start.lab.proc, { pid: 700, start: 1000 })
  await start.lab.directory.list()
  return commit.session
}

/** What an agent writes about itself with its first CFAB command. */
function registers(start: StartLab, pid: number, began: number, over: Record<string, unknown> = {}): void {
  start.lab.write(SID, {
    connection: 'not_connected', helper: null, name: 'factory: cart-sync', type: 'factory', link: a_link({ feature: 'cart-sync', title: 'Cart sync' }),
    agent: { name: 'claude', pid, start: began, boot: 'boot-a' }, status: { state: 'unknown', kind: null, source: 'none', since: stamp(T0) }, ...over
  })
}

const only = async (start: StartLab): Promise<SessionInfo> => {
  const list = await start.lab.directory.list()
  assert.equal(list.length, 1, JSON.stringify(list.map(({ id, name }) => [id, name])))
  return list[0]
}

export function fallbackChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R12-T1] an account that cannot hold sessions starts agents as today', () => withStarts(account, OFF, async (start) => {
      const { session } = await start.start({ attachment: STOCK_ALERTS, request: 'plan it' })
      assert.deepEqual(start.terminals.map(({ command }) => command), [['/opt/claude/versions/2.1.9', 'plan it']])
      assert.deepEqual([session.hold, session.job], ['app', 'planner'])
    })],
    ['[R12-T2] with all checks true the fallback is not used', () => withStarts(account, {}, async (start) => {
      const commit = await start.start()
      start.record(SID, 500)
      await start.lab.clock.advance(SECOND)
      assert.equal(commit.session.id, SID)
      assert.deepEqual(await start.registry.list(), [])
    })],
    ['[R12-T3] a launcher that became the agent keeps its terminal, and the app holds it', () => withStarts(account, {}, async (start) => {
      const commit = await start.start()
      start.terminal.say('cfab: this session is not held (its helper does not answer); starting claude directly\r\nWelcome')
      start.becomes(start.terminal, ['claude', '--model', 'm'])
      await start.lab.clock.advance(SECOND)
      const { session } = commit
      assert.equal(session.hold, 'app')
      assert.equal(start.terminals.length, 1)
      start.terminal.say(' back')
      assert.match(Buffer.from(start.lab.directory.getScrollback(session.id)).toString(), /Welcome back$/)
      assert.match(session.notHeld ?? '', /its helper does not answer/)
    })],
    ['[R12-T4] the questions of the launcher are not shown a second time', () => {
      const facts = { background: '\x1b]11;rgb:1e1e/1e1e/2e2e\x1b\\' }
      return withStarts(account, { facts }, async (start) => {
        const commit = await start.start()
        start.terminal.say('\x1b]11;?\x1b\\Welcome')
        start.becomes(start.terminal, ['claude'])
        await start.lab.clock.advance(SECOND)
        const window = new HandWindow()
        start.lab.directory.attachView(commit.session.id, window.contents, 'interactive')
        assert.equal(Buffer.from(start.lab.directory.getScrollback(commit.session.id, window.contents)).toString(), 'Welcome')
        assert.deepEqual(start.terminal.written, [facts.background])
      })
    }],
    ['[R12-T5] a bot of the app says that it ends with the app', () => withStarts(account, OFF, async (start) => {
      const claude = whereHeld((await start.start({ attachment: STOCK_ALERTS })).session)
      const codex = whereHeld((await start.start({ client: 'codex' })).session)
      assert.match(claude, /ends with the app/)
      assert.match(codex, /ends with the app/)
      assert.match(codex, /Codex/)
      assert.doesNotMatch(claude, /Codex/)
    })],
    ['[R12-T6] an agent of the app that registered is one bot, not two', () => withStarts(account, OFF, async (start) => {
      const { id } = await fallbackPlanner(start)
      registers(start, 700, 1000)
      const bot = await only(start)
      assert.deepEqual([bot.id, bot.hold, bot.look], [id, 'app', 'working'])
      assert.deepEqual([bot.name, bot.job, bot.link?.feature], ['factory: cart-sync', 'factory', 'cart-sync'])
      assert.deepEqual(bot.attachment, { type: 'feature', ref: 'store-ops/cart-sync' })
    })],
    ['the run of a factory bot that the app holds is found through its record', async () => {
      const run = { id: 'r1', paused: false, done: 4, total: 9, steps: [] }
      const active = { run: { run_id: 'r1', phase: 'execute', testing_pause: null, requirements_completed: 4, requirements_total: 9 } }
      const asked: string[] = []
      const runs = {
        shownOf: async ({ id }: { id: string }) => (id === SID ? run : undefined),
        activeOf: async ({ id }: { id: string }) => { asked.push(id); return [active] }
      } as unknown as NonNullable<StartOptions['lab']>['runs']
      await withStarts(account, { ...OFF, lab: { runs } }, async (start) => {
        const { id } = await fallbackPlanner(start)
        registers(start, 700, 1000)
        const bot = await only(start)
        assert.deepEqual([bot.id, bot.hold, bot.run], [id, 'app', run])
        assert.deepEqual((await start.lab.directory.endFacts([id]))[0].runs.map((each) => each.id), ['r1'])
        assert.deepEqual(asked, [SID])
      })
    }],
    ['a restart repeats the job it was started with, whatever the record says by now', () => withStarts(account, OFF, async (start) => {
      const { id } = await fallbackPlanner(start)
      registers(start, 700, 1000)
      assert.equal((await only(start)).job, 'factory')
      start.terminals[0].end(0)
      const { context } = await start.coordinator.prepare(1, { flowId: 'again', source: { kind: 'restart', sessionId: id } })
      assert.deepEqual([context.agentType, context.attachment], ['planner', STOCK_ALERTS])
    })],
    ['a start answers its launcher with what the view that will show it can do', () => withStarts(account, {}, async (start) => {
      const background = '\x1b]11;rgb:1e1e/1e1e/2e2e\x1b\\'
      await start.start({ view: { facts: { background } } })
      start.terminal.say('\x1b]11;?\x1b\\')
      assert.deepEqual(start.terminal.written, [background])
    })],
    ['[R12-T7] an agent of the app is never shown as not connected', () => withStarts(account, OFF, async (start) => {
      await fallbackPlanner(start)
      registers(start, 700, 1000)
      const bot = await only(start)
      assert.notEqual(bot.look, 'not-connected')
      assert.notEqual(bot.state, 'not-connected')
      assert.equal(bot.openElsewhere, 0)
    })],
    ['[R12-T8] the same process number with another start time is another session', () => withStarts(account, OFF, async (start) => {
      const { id, name, link } = await fallbackPlanner(start)
      registers(start, 700, 900)
      const bot = (await start.lab.directory.list()).find((each) => each.id === id)
      assert.equal(bot?.name, name)
      assert.deepEqual([bot?.link, bot?.attachment], [link, STOCK_ALERTS])
    })],
    ['[R12-T9] an agent typed in a shell of the app is a bot of its own', () => withStarts(account, OFF, async (start) => {
      start.nextPid = 800
      await start.lab.directory.spawn({ agentType: 'shell', cwd: start.lab.root })
      writeProcess(start.lab.proc, { pid: 801, parent: 800, start: 1000 })
      registers(start, 801, 1000)
      const list = await start.lab.directory.list()
      assert.deepEqual(list.map(({ agentType, hold }) => [agentType, hold]).sort(), [['factory', 'none'], ['shell', 'app']])
    })],
    ['[R12-T10] after its end the bot stays one entry until it is closed', () => withStarts(account, OFF, async (start) => {
      const { id } = await fallbackPlanner(start)
      registers(start, 700, 1000)
      await only(start)
      start.lab.end(700)
      start.terminal.end(0)
      registers(start, 700, 1000, CLOSED)
      assert.equal((await only(start)).id, id)
      assert.deepEqual(await start.lab.directory.listEnded(), [])
      start.lab.directory.remove(id)
      assert.deepEqual(await start.lab.directory.list(), [])
      assert.deepEqual((await start.lab.directory.listEnded()).map((bot) => [bot.id, bot.canReopen]), [[SID, true]])
    })],
    ['[R12-T11] an agent of the app that exited is ended and needs nobody', () => withStarts(account, OFF, async (start) => {
      await fallbackPlanner(start)
      start.terminal.end(1)
      const bot = await only(start)
      assert.deepEqual([bot.look, bot.need], ['ended', null])
      assert.equal(countBots([bot]).bots, 0)
    })],
    ['[R12-T12] Crew says that sessions are off', () => withStarts(account, OFF, async (start) => {
      assert.equal(start.lab.directory.pageNote(), 'Sessions are off, so new bots end with their window.')
      assert.equal(SESSIONS_ARE_OFF, start.lab.directory.pageNote())
      removeFile(offFile(start.lab.root))
      assert.equal(start.lab.directory.pageNote(), null)
    })],
    ['[R12-T13] bots that are held already can still be opened and ended with sessions off', () => {
      const calls: string[][] = []
      const endSessions = async (ids: string[]): Promise<{ id: string; how: string; reason: null }[]> => {
        calls.push(ids)
        return ids.map((id) => ({ id, how: 'ended', reason: null }))
      }
      return withStarts(account, { ...OFF, lab: { endSessions } }, async (start) => {
        const helper = start.lab.bot(SID, {}, new MadeUpHelper())
        start.lab.store.readAll()
        start.lab.directory.attachView(SID, new HandWindow().contents, 'interactive', viewArgs('k1'))
        await settled()
        assert.equal(helper.side.messages('hello').length, 1)
        await start.lab.directory.end([SID])
        assert.deepEqual(calls, [[SID]])
      })
    }],
    ['[R12-T14] when the direct start fails too, the commit fails and no bot is left', () => withStarts(account, { ...OFF, refuses: 'no such file' }, async (start) => {
      const commit = await start.start()
      assert.match(commit.failure, /no such file/)
      assert.deepEqual(await start.lab.directory.list(), [])
    })]
  ]
}
