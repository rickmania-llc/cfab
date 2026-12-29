import assert from 'node:assert/strict'
import { mkdtempSync } from 'node:fs'
import { join } from 'node:path'
import { buildAgentLaunchCommand } from '../../src/main/sessions/agentLaunchArgs'
import type { Account } from '../../src/main/sessions/held/places'
import { canHold, heldStartLine } from '../../src/main/sessions/held/runtime'
import type { AgentLaunchAttachment } from '../../src/shared/agentLaunch'
import type { AgentClient } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { settled, wait } from './doubles'
import { SECOND, SID, stamp, T0 } from './fixtures'
import { HandWindow, MadeUpHelper } from './madeUpHelper'
import type { Definition } from './runner'
import {
  aHeldAccount, makeUnrunnable, putFile, PYTHON, removeFile, replayText, STOCK_ALERTS, withStarts, type StartLab
} from './startLab'
import { viewArgs } from './viewLab'

const RUNTIME = { interpreter: '/usr/bin/python3', entry: '/d/cfab/sessions/run.py' }
const LEAD = [RUNTIME.interpreter, '-I', '-S', RUNTIME.entry, 'start', '--register']
const OTHER = '9c0d1e2f3a4b5c6d'

function line(work?: AgentLaunchAttachment, client: AgentClient = 'claude', job = 'planner', argv: string[] = []): string[] {
  return heldStartLine(RUNTIME, { job, work, client, argv })
}

/** Gives the bot a helper that answers and joins it from a window. */
async function join_(start: StartLab, id: string): Promise<MadeUpHelper> {
  const helper = new MadeUpHelper()
  start.lab.helpers.set(`/r/${id}.sock`, helper)
  start.lab.directory.attachView(id, new HandWindow().contents, 'interactive', viewArgs('k1'))
  await settled()
  return helper
}

const socketOf = (id: string, pid: number): Record<string, unknown> => ({ helper: { pid, start: pid, version: '1.0.3', proto: 1, socket: `/r/${id}.sock` } })

const status = (state: string, source: string): Record<string, unknown> => ({ state, kind: null, source, since: stamp(T0) })

/** A held start whose record is there. */
async function held(start: StartLab, request?: string): Promise<{ id: string }> {
  const commit = await start.start({ attachment: STOCK_ALERTS, request })
  const pid = 7000
  start.lab.process(pid)
  start.record(SID, start.terminal.pid, { ...socketOf(SID, pid), status: status('idle', 'none') })
  await start.lab.clock.advance(SECOND / 5)
  return { id: commit.session.id }
}

const noteOf = async (start: StartLab): Promise<string | undefined> => (await start.lab.directory.list()).find(({ id }) => id === SID)?.launchStartup?.state

function reports(start: StartLab, over: Record<string, unknown>): void {
  const record = start.lab.store.get(SID) as unknown as Record<string, unknown>
  start.lab.write(SID, { ...record, ...over, revision: Number(record.revision) + 1 })
}

export function startingChecks(account: ThrowawayAccount): Definition[] {
  const folder = (): string => mkdtempSync(join(account.root, 'a'))
  const ask = (made: Account, platform = 'linux', client: AgentClient = 'claude'): string | null => canHold(platform, client, made).reason
  return [
    ['[R8-T1] a start is held when all four checks are true', () => {
      const root = folder()
      assert.deepEqual(canHold('linux', 'claude', aHeldAccount(root)), {
        runtime: { interpreter: PYTHON, entry: join(root, 'd/cfab/sessions/run.py') }, reason: null
      })
    }],
    ['[R8-T2] each check that fails alone says no and names its reason', () => {
      const changed = (change: (made: Account, root: string) => void): string | null => {
        const root = folder()
        const made = aHeldAccount(root)
        change(made, root)
        return ask(made)
      }
      const reasons = [
        ask(aHeldAccount(folder()), 'darwin'),
        ask(aHeldAccount(folder()), 'linux', 'codex'),
        changed((_, root) => putFile(join(root, 'c/cfab/sessions.off'))),
        changed((made) => { made.env.CFAB_SESSIONS = 'off' }),
        changed((_, root) => removeFile(join(root, 'd/cfab/sessions/run.py'))),
        changed((_, root) => {
          putFile(join(root, 'python3'))
          makeUnrunnable(join(root, 'python3'))
          putFile(join(root, 'd/cfab/sessions/interpreter'), join(root, 'python3'))
        })
      ]
      assert.ok(reasons.every(Boolean), JSON.stringify(reasons))
      assert.equal(new Set(reasons).size, reasons.length)
    }],
    ['[R8-T3] versions are compared by their numbers', () => {
      const isHeld = (version: string | null): boolean => ask(aHeldAccount(folder(), version)) === null
      assert.deepEqual(['1.0.2', '1.0.3', '1.0.10', '1.1.0', '0.0.0.dev0', 'banana', '', null].map(isHeld),
        [false, true, true, true, true, false, false, false])
    }],
    ['[R8-T4] the launcher is started with the job, the work and the agent\'s name', async () => {
      assert.deepEqual(line(STOCK_ALERTS, 'claude', 'planner', ['--model', 'm']),
        [...LEAD, 'planner', '--feature', 'store-ops/stock-alerts', 'claude', '--model', 'm'])
      await withStarts(account, {}, async (start) => {
        await start.start({ attachment: STOCK_ALERTS })
        assert.deepEqual(start.terminal.command.slice(4), ['start', '--register', 'planner', '--feature', 'store-ops/stock-alerts', 'claude'])
        assert.ok(start.terminal.command.every((part) => !part.includes('versions/2.1.9')))
      })
    }],
    ['[R8-T5] each kind of work has its option, and a quest is registered as its epic', () => {
      const options = (work?: AgentLaunchAttachment): string[] => line(work).slice(LEAD.length + 1, -1)
      assert.deepEqual([
        options({ type: 'epic', ref: 'store-ops' }), options({ type: 'roadmap', ref: 'store-ops/launch' }),
        options({ type: 'project', ref: 'storefront' }), options({ type: 'quest', ref: 'store-ops/pricing' }), options()
      ], [['--epic', 'store-ops'], ['--roadmap', 'store-ops/launch'], ['--project', 'storefront'], ['--epic', 'store-ops'], []])
    }],
    ['[R8-T6] Antigravity is started by its own name', () => {
      assert.deepEqual(line(undefined, 'agy', 'knowledge'), [...LEAD, 'knowledge', 'agy'])
    }],
    ['[R8-T7] the agent\'s arguments are those of today', () => {
      const request = 'Plan it; rm -rf "$HOME"'
      const { argv } = buildAgentLaunchCommand({
        client: 'claude', claudeArgs: '--permission-mode plan', intent: { kind: 'literal', text: request },
        choices: { model: { kind: 'explicit', value: 'm-1' }, effort: { kind: 'explicit', value: 'high' } }
      })
      const made = line(STOCK_ALERTS, 'claude', 'planner', argv)
      assert.deepEqual(made.slice(made.indexOf('claude') + 1), argv)
      assert.deepEqual(argv.filter((part) => part.includes('Plan it')), [request])
    }],
    ['[R8-T8] the hidden terminal has the size of the view that will show the bot', () => withStarts(account, {}, async (start) => {
      await start.start({ view: { cols: 160, rows: 11 } })
      assert.deepEqual(start.terminal.size, { cols: 160, rows: 11 })
    })],
    ['[R8-T9] the commit answers with the id of the record that appeared', () => withStarts(account, {}, async (start) => {
      const commit = await start.start()
      assert.equal(start.terminal.pid, 500)
      assert.equal(commit.isAnswered, false)
      start.record(SID, 500)
      await start.lab.clock.advance(SECOND)
      assert.deepEqual([commit.session.id, commit.session.hold], [SID, 'helper'])
    })],
    ['[R8-T10] a record of another start is not taken', () => withStarts(account, {}, async (start) => {
      const commit = await start.start()
      start.record(OTHER, 900)
      await start.lab.clock.advance(SECOND)
      assert.equal(commit.isAnswered, false)
      start.record(SID, 500)
      await start.lab.clock.advance(SECOND)
      assert.equal(commit.session.id, SID)
    })],
    ['[R8-T11] two starts at once each get their own bot', () => withStarts(account, {}, async (start) => {
      const first = await start.start()
      const second = await start.start()
      assert.deepEqual(start.terminals.map(({ pid }) => pid), [500, 600])
      start.record(OTHER, 600)
      await start.lab.clock.advance(SECOND)
      start.record(SID, 500)
      await start.lab.clock.advance(SECOND)
      assert.deepEqual([first.session.id, second.session.id], [SID, OTHER])
    })],
    ['[R8-T12] a start whose work is not found is tried once more without it', () => withStarts(account, {}, async (start) => {
      const commit = await start.start({ attachment: { type: 'feature', ref: 'store-ops/gone' } })
      start.terminal.end(2)
      await wait()
      assert.equal(start.terminals.length, 2)
      assert.deepEqual(start.terminal.command.slice(4), ['start', '--register', 'planner', 'claude'])
      start.record(SID, start.terminal.pid)
      await start.lab.clock.advance(SECOND)
      assert.equal(commit.session.id, SID)
    })],
    ['[R8-T13] the retry happens once, and only for exit code 2', () => withStarts(account, {}, async (start) => {
      const outcomes: [number, boolean][] = []
      for (const [code, attachment] of [[2, STOCK_ALERTS], [1, STOCK_ALERTS], [2, undefined]] as const) {
        const before = start.terminals.length
        const commit = await start.start({ attachment })
        for (let turn = 0; turn < 3; turn += 1) {
          start.terminal.end(code)
          await wait()
        }
        outcomes.push([start.terminals.length - before, commit.failure !== ''])
      }
      assert.deepEqual(outcomes, [[2, true], [1, true], [1, true]])
    })],
    ['[R8-T14] a start that fails says the last line the launcher printed, without control characters', () => withStarts(account, {}, async (start) => {
      const commit = await start.start()
      start.terminal.say('one\r\n\x1b[31mno such model\x1b[0m\r\n\r\n')
      start.terminal.end(1)
      await settled()
      assert.ok(commit.failure.includes('no such model'), commit.failure)
      assert.doesNotMatch(commit.failure, /\p{Cc}|\bone\b/u)
    })],
    ['[R8-T14] what puts the terminal right again after the last line is not taken for words', () => withStarts(account, {}, async (start) => {
      const commit = await start.start()
      start.terminal.say('no such model\r\n\x1b[?25h\x1b[0 q\x1b(B\x0f\x1b[m\x1b>\x1b]104\x1b\\')
      start.terminal.end(1)
      await settled()
      assert.equal(commit.failure, 'The agent did not start: no such model')
    })],
    ['[R8-T15] a start that fails without a word still says something', () => withStarts(account, {}, async (start) => {
      const commit = await start.start()
      start.terminal.end(127)
      await settled()
      assert.ok(commit.failure.includes('127'), commit.failure)
    })],
    ['[R8-T16] after 20 seconds without an outcome the terminal becomes a session of the app', () => withStarts(account, {}, async (start) => {
      const commit = await start.start()
      await start.lab.clock.advance(19.9 * SECOND)
      assert.equal(commit.isAnswered, false)
      await start.lab.clock.advance(SECOND / 10)
      assert.equal(commit.session.hold, 'app')
      start.terminal.say('on the same terminal')
      assert.match(replayText(start.registry.getScrollback(commit.session.id)), /on the same terminal/)
      assert.equal(start.terminals.length, 1)
    })],
    ['[R8-T17] the hidden terminal closes when the bot\'s view is connected', () => withStarts(account, {}, async (start) => {
      await held(start)
      assert.equal(start.terminal.isClosed, false)
      await join_(start, SID)
      assert.equal(start.terminal.isClosed, true)
    })],
    ['[R8-T18] without a view the hidden terminal closes after 10 seconds', () => withStarts(account, {}, async (start) => {
      await start.start()
      start.record(SID, 500)
      // Found with the next look, a tenth of a second later.
      await start.lab.clock.advance(SECOND / 10)
      await start.lab.clock.advance(9.9 * SECOND)
      assert.equal(start.terminal.isClosed, false)
      await start.lab.clock.advance(SECOND / 10)
      assert.equal(start.terminal.isClosed, true)
    })],
    ['[R8-T19] the hidden terminal is never closed before the record is there', () => withStarts(account, {}, async (start) => {
      const commit = await start.start()
      for (let second = 0; second < 15; second += 1) {
        assert.equal(start.terminal.isClosed, false)
        await start.lab.clock.advance(SECOND)
      }
      start.record(SID, 500)
      await start.lab.clock.advance(SECOND)
      assert.deepEqual([commit.session.id, start.terminal.isClosed], [SID, false])
    })],
    ['[R8-T20] closing the hidden terminal does not end the bot', () => withStarts(account, {}, async (start) => {
      const killed: unknown[] = []
      const kill = process.kill.bind(process)
      process.kill = ((...given: unknown[]) => killed.push(given)) as never
      try {
        await held(start)
        const helper = await join_(start, SID)
        assert.deepEqual(start.terminal.signals, ['SIGHUP'])
        assert.deepEqual(helper.side.messages('end'), [])
        assert.equal(helper.side.isClosed, false)
        assert.deepEqual(killed, [])
      } finally {
        process.kill = kill
      }
    })],
    ['[R8-T21] the launcher\'s questions are answered once with what the probe found out', () => {
      const facts = { background: '\x1b]11;rgb:1e1e/1e1e/2e2e\x1b\\', attributes: '\x1b[?62;22c' }
      return withStarts(account, { facts }, async (start) => {
        await start.start()
        start.terminal.say('\x1b]11;?\x1b')
        start.terminal.say('\\\x1b[')
        start.terminal.say('c')
        start.terminal.say('more output')
        assert.deepEqual(start.terminal.written, [facts.background, facts.attributes])
      })
    }],
    ['[R8-T22] the start\'s own window is not counted as another terminal', () => withStarts(account, {}, async (start) => {
      await held(start)
      const elsewhere = async (): Promise<number> => (await start.lab.directory.list())[0].openElsewhere
      assert.equal(await elsewhere(), 0)
      await join_(start, SID)
      await start.lab.clock.advance(5 * SECOND)
      assert.equal(await elsewhere(), 0)
    })],
    ['[R8-T23] the note about the first request ends with the first report of the agent', () => withStarts(account, {}, async (start) => {
      await held(start, 'plan it')
      const notes: (string | undefined)[] = []
      for (const [state, source] of [['idle', 'none'], ['working', 'screen'], ['working', 'agent']]) {
        reports(start, { status: status(state, source) })
        notes.push(await noteOf(start))
      }
      assert.deepEqual(notes, ['queued-at-launch', 'queued-at-launch', undefined])
    })],
    ['[R8-T24] the note about the first request ends with the bot', () => withStarts(account, {}, async (start) => {
      await start.start({ request: 'plan it' })
      start.record(SID, 500, { status: status('idle', 'none') })
      await start.lab.clock.advance(SECOND)
      assert.equal(await noteOf(start), 'queued-at-launch')
      reports(start, { ended: { at: stamp(T0), how: 'ended', cause: 'exit', exit_code: 0, signal: null } })
      const [ended] = await start.lab.directory.listEnded()
      assert.equal(ended.id, SID)
      assert.notEqual(ended.launchStartup?.state, 'queued-at-launch')
    })],
    ['[R8-T25] a repeated commit with another size is the same commit', () => withStarts(account, {}, async (start) => {
      const request = await start.prepare()
      const first = start.coordinator.commit(1, start.commitArgs(request, { view: { cols: 160, rows: 11 } }))
      const second = start.coordinator.commit(1, start.commitArgs(request, { view: { cols: 120, rows: 30 } }))
      await wait()
      start.record(SID, 500)
      await start.lab.clock.advance(SECOND)
      assert.deepEqual(await second, await first)
      assert.equal(start.terminals.length, 1)
    })],
    ['[R8-T26] the start line is not logged', () => withStarts(account, {}, async (start) => {
      const said: string[] = []
      const real = { ...console }
      for (const name of ['log', 'info', 'warn', 'error', 'debug'] as const) console[name] = (...given: unknown[]) => void said.push(given.map(String).join(' '))
      try {
        const good = await start.start({ request: 'hunter2 plan' })
        start.record(SID, 500)
        await start.lab.clock.advance(SECOND)
        assert.equal(good.session.id, SID)
        const bad = await start.start({ request: 'hunter2 plan' })
        start.terminal.end(1)
        await settled()
        said.push(bad.failure)
      } finally {
        Object.assign(console, real)
      }
      assert.ok(start.terminals.every(({ command }) => command.at(-1) === 'hunter2 plan'))
      assert.doesNotMatch(said.join('\n'), /hunter2/)
    })]
  ]
}

