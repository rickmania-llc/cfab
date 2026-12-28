import assert from 'node:assert/strict'
import { mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { CliInvoker, type CliInvokerDeps } from '../../src/main/cli/CliInvoker'
import type { SpawnResult } from '../../src/main/cli/spawn'
import { BotRuns } from '../../src/main/sessions/botRuns'
import { Processes } from '../../src/main/sessions/held/processes'
import type { SessionRecordFile } from '../../src/main/sessions/held/record'
import { getRun, getRuns } from '../../src/main/store/loaders/factory'
import { endQuestion, startedAgainText } from '../../src/shared/bots/botText'
import { IPC_CHANNELS, type EndFacts, type ReopenResult } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, settled, wait } from './doubles'
import { a_link, aRecord, SECOND, SID, stamp, STORE, T0, writeProcess } from './fixtures'
import type { Definition } from './runner'
import { putFile, STOCK_ALERTS, withStarts, type StartLab, type StartOptions } from './startLab'
import { viewArgs } from './viewLab'

const TWO = '4b7e2d1c9a8f6053'
const THREE = '5c8f3e2d0b9a7164'
const ENDED = { at: stamp(T0), how: 'ended', cause: 'end', exit_code: 0, signal: null }

function facts(over: Partial<EndFacts> = {}): EndFacts {
  return {
    id: SID, name: 'factory: order-history', agentType: 'factory', hold: 'helper', look: 'resting', need: null, runs: [], programs: [],
    isConversationKnown: false, ...over
  }
}

const run = (over: Partial<EndFacts['runs'][number]> = {}): EndFacts['runs'][number] => ({ id: 'r1', phase: 'executing', isPaused: false, done: 4, total: 9, ...over })
const textOf = (over: Partial<EndFacts> = {}): string => endQuestion([facts(over)]).bots[0].sentences.join(' ')

/** Puts the state of a run into a store. */
function putRun(store: string, id: string, state: Record<string, unknown>): void {
  putFile(join(store, 'factory/runs', id, 'run-state.json'), JSON.stringify({ run_id: id, status: 'running', phase: 'executing', ...state }))
}

const runsIn = (store: string): BotRuns => new BotRuns({ store: async () => store, runs: (at) => getRuns(at), run: (at, id) => getRun(at, id) })
const idsOf = async (record: SessionRecordFile, store: string): Promise<string[]> => (await runsIn(store).activeOf(record)).map(({ id }) => id).sort()

interface Call { argv: string[]; timeoutMs: number }

const answer = (sessions: { id: string; how: string; reason?: string | null }[]): SpawnResult => {
  const failed = sessions.some(({ how }) => how === 'failed')
  const body = failed
    ? { ok: false, verb: 'sessions end', error: { code: 'PRECONDITION', message: 'some', details: { sessions } } }
    : { ok: true, verb: 'sessions end', post_cascade: { statuses: {}, files_touched: [], sessions } }
  return { stdout: JSON.stringify(body), stderr: '', exitCode: failed ? 1 : 0 }
}

/** A `cfab` that only writes down how it was called. */
function aCli(reply: (argv: string[]) => SpawnResult | Promise<SpawnResult>): { invoker: CliInvoker; calls: Call[] } {
  const calls: Call[] = []
  const spawn = (async (argv: string[], options?: { timeoutMs?: number }) => {
    calls.push({ argv, timeoutMs: options?.timeoutMs ?? 0 })
    return reply(argv)
  }) as CliInvokerDeps['spawn']
  return { invoker: new CliInvoker({ getCfabDir: async () => STORE, spawn }), calls }
}

const allEnded = (argv: string[]): SpawnResult => answer(argv.slice(2).filter((part) => !part.startsWith('--')).map((id) => ({ id, how: 'ended' })))

async function endLab(account: ThrowawayAccount, reply = allEnded): Promise<{ lab: Lab; calls: Call[]; removed: string[] }> {
  const { invoker, calls } = aCli(reply)
  const removed: string[] = []
  const lab = await new Lab(account, { endSessions: (ids) => invoker.endSessions(ids), onEnded: (id) => void removed.push(id) }).begin()
  return { lab, calls, removed }
}

const OFF_THEN_ENDS = (reply = allEnded): { options: StartOptions; calls: Call[] } => {
  const { invoker, calls } = aCli(reply)
  return { calls, options: { prepare: (_, root) => putFile(join(root, 'c/cfab/sessions.off')), lab: { endSessions: (ids) => invoker.endSessions(ids) } } }
}

/** An ended bot that can come back, and the process its helper gets then. */
function anEndedBot(start: StartLab, over: Record<string, unknown> = {}): void {
  start.lab.write(SID, { ended: ENDED, started_at: stamp(T0), ...over })
}

function runsAgain(start: StartLab, over: Record<string, unknown> = {}): void {
  start.record(SID, start.terminal.pid, { started_at: stamp(start.lab.clock.now()), ended: null, revision: 2, ...over })
}

class Reopening {
  answer: ReopenResult | null = null

  get isAnswered(): boolean {
    return this.answer !== null
  }
}

async function reopen(start: StartLab): Promise<Reopening> {
  const waiting = new Reopening()
  void start.lab.directory.reopen([SID], viewArgs('likely')).then(([answered]) => { waiting.answer = answered })
  await wait()
  return waiting
}

/** The agent said why it stopped, and stopped. */
async function stopsAtOnce(start: StartLab): Promise<Reopening> {
  anEndedBot(start)
  const reopening = await reopen(start)
  runsAgain(start, { status: { state: 'idle', kind: null, source: 'none', since: stamp(T0) } })
  await start.lab.clock.advance(SECOND / 2)
  start.terminal.say('No conversation found\r\n')
  const record = start.lab.store.get(SID) as unknown as Record<string, unknown>
  start.lab.write(SID, { ...record, revision: 3, ended: { at: stamp(start.lab.clock.now()), how: 'unexpected', cause: 'crash', exit_code: 1, signal: null } })
  start.terminal.end(1)
  await start.lab.clock.advance(3 * SECOND)
  return reopening
}

/** Every text below a folder. */
function textsBelow(folder: string): string[] {
  return readdirSync(folder, { recursive: true, encoding: 'utf8' }).map((name) => join(folder, name))
    .filter((path) => statSync(path, { throwIfNoEntry: false })?.isFile()).map((path) => readFileSync(path, 'latin1'))
}

export function endingChecks(account: ThrowawayAccount): Definition[] {
  const folder = (): string => mkdtempSync(join(account.root, 'e'))
  const tree = (...made: Parameters<typeof writeProcess>[1][]): { proc: string; processes: Processes } => {
    const proc = folder()
    for (const each of made) writeProcess(proc, each)
    return { proc, processes: new Processes(proc) }
  }
  return [
    ['[R11-T1] the question for one bot names it', () => {
      const question = endQuestion([facts()])
      assert.deepEqual([question.title, question.button], ['End factory: order-history?', 'End bot'])
    }],
    ['[R11-T2] the question for several bots has a paragraph for each', () => {
      const names = ['planner: a', 'factory: b', 'review: c']
      const question = endQuestion(names.map((name, index) => facts({ id: `b${index}`, name })))
      assert.deepEqual([question.title, question.button], ['End 3 bots?', 'End 3 bots'])
      assert.deepEqual(question.bots.map(({ name }) => name), names)
    }],
    ['[R11-T3] a working bot is said to work', () => {
      assert.equal(textOf({ look: 'working' }), "It is working right now. Helpers inside the agent can't be seen from here.")
    }],
    ['[R11-T4] a waiting bot is said to wait', () => {
      const text = textOf({ look: 'waiting', need: 'permission' })
      assert.ok(text.includes('It is waiting for permission.'))
      assert.doesNotMatch(text, /working/)
    }],
    ['[R11-T5] an active run is named with its step', () => {
      assert.equal(textOf({ runs: [run()] }),
        "Its factory run is still going, at step 5 of 9. Ending the bot stops the work, but it doesn't cancel the run. You can resume the run later.")
    }],
    ['[R11-T6] the step never goes beyond the last one', () => {
      assert.doesNotMatch(textOf({ runs: [run({ done: 9 })] }), /step 10 of 9/)
    }],
    ['[R11-T7] a run that no longer builds is named by its phase', () => {
      const [sentence] = endQuestion([facts({ runs: [run({ phase: 'qc', done: 9 })] })]).bots[0].sentences
      assert.match(sentence, /Check/)
      assert.doesNotMatch(sentence, /step/)
    }],
    ['[R11-T8] a paused run is said to wait for the user', () => {
      assert.ok(textOf({ runs: [run({ phase: 'testing', isPaused: true })] }).includes('Its factory run is paused and waits for you.'))
    }],
    ['[R11-T9] programs below the agent are named', () => {
      assert.ok(textOf({ programs: ['node', 'npm'] }).includes('Still running in it: node, npm.'))
    }],
    ['[R11-T10] a known conversation is said to be kept', () => {
      const kept = 'The conversation is kept, so you can also reopen the bot.'
      assert.ok(textOf({ isConversationKnown: true }).includes(kept))
      assert.ok(!textOf().includes(kept))
    }],
    ['[R11-T11] what the app holds is said to be gone after its end', () => {
      assert.ok(textOf({ hold: 'app', agentType: 'planner' }).includes("It is held by this app, so it can't be reopened here."))
      const shell = endQuestion([facts({ hold: 'app', agentType: 'shell', name: 'storefront' })])
      assert.deepEqual([shell.bots[0].sentences, shell.button], [['The shell and everything running in it end.'], 'End shell'])
    }],
    ['[R11-T12] everything that is true stands in the order of the table', () => {
      const { sentences } = endQuestion([facts({ look: 'working', runs: [run()], programs: ['node'], isConversationKnown: true })]).bots[0]
      const parts = [/working right now/, /factory run/, /Still running/, /conversation is kept/]
      const places = parts.map((part) => sentences.findIndex((sentence) => part.test(sentence)))
      assert.ok(places.every((place, index) => place >= 0 && (index === 0 || place > places[index - 1])), JSON.stringify(sentences))
      assert.doesNotMatch(sentences.join(' '), /waiting|this app/)
    }],
    ['[R11-T13] asking what an end would mean ends nothing', () => {
      const { options, calls } = OFF_THEN_ENDS()
      return withStarts(account, options, async (start) => {
        const shell = await start.lab.directory.spawn({ agentType: 'shell', cwd: start.lab.root })
        start.lab.write(SID, start.lab.live())
        const asked = await start.lab.directory.endFacts([SID, shell.id])
        assert.deepEqual(asked.map(({ id }) => id), [SID, shell.id])
        assert.deepEqual([calls, start.terminal.signals], [[], []])
      })
    }],
    ['[R11-T14] a run belongs to the bot it names', async () => {
      const store = folder()
      putRun(store, 'by-id', { session: { id: SID } })
      putRun(store, 'by-talk', { session: { agent: 'claude', conversation_id: 'c-1' } })
      putRun(store, 'by-earlier-talk', { session: { agent: 'claude', conversation_id: 'c-0' } })
      putRun(store, 'by-link', {})
      const record = aRecord({ conversation: { id: 'c-1', earlier: ['c-0'] }, link: a_link({ kind: 'run', run_id: 'by-link', store }) })
      assert.deepEqual(await idsOf(record, store), ['by-earlier-talk', 'by-id', 'by-link', 'by-talk'])
    }],
    ['[R11-T15] runs of others and finished runs do not count', async () => {
      const store = folder()
      putRun(store, 'finished', { status: 'completed', session: { id: SID } })
      putRun(store, 'of-b', { session: { id: TWO, agent: 'claude', conversation_id: 'c-1' } })
      putRun(store, 'of-agy', { session: { agent: 'agy', conversation_id: 'c-1' } })
      assert.deepEqual(await idsOf(aRecord({ link: a_link({ store }) }), store), [])
    }],
    ['[R11-T16] runs are looked for in the app\'s store and in the store of the link', async () => {
      const [own, linked] = [folder(), folder()]
      putRun(own, 'r1', { session: { id: SID } })
      putRun(linked, 'r2', { session: { id: SID } })
      assert.deepEqual(await idsOf(aRecord({ link: a_link({ store: linked }) }), own), ['r1', 'r2'])
      assert.deepEqual(await idsOf(aRecord({ link: a_link({ store: own }) }), own), ['r1'])
    }],
    ['[R11-T17] the run loader passes on which session a run belongs to', async () => {
      const store = folder()
      putRun(store, 'a', { session: { id: SID, agent: 'claude', conversation_id: 'c-1' } })
      putRun(store, 'b', {})
      putRun(store, 'c', { session: 'x' })
      const { runs } = await getRuns(store)
      const sessions = Object.fromEntries(runs.map(({ run_id, session }) => [run_id, session]))
      assert.deepEqual(sessions, { a: { id: SID, agent: 'claude', conversation_id: 'c-1' }, b: null, c: null })
      assert.deepEqual((await getRun(store, 'a'))?.session, sessions.a)
    }],
    ['[R11-T18] programs below an agent are named once, without the agent and without arguments', () => {
      const { processes } = tree({ pid: 10, exe: '/x/claude' }, { pid: 11, parent: 10, exe: '/x/node' }, { pid: 12, parent: 11, exe: '/y/node' },
        { pid: 13, parent: 10, exe: '/x/npm', argv: ['npm', '--token=abc'] })
      const programs = processes.programsBelow(10)
      assert.deepEqual(programs, ['node', 'npm'])
      assert.doesNotMatch(JSON.stringify(programs), /abc/)
    }],
    ['[R11-T19] an agent with nothing below it has no programs, and one that ends meanwhile is left out', () => {
      const { proc, processes } = tree({ pid: 10, exe: '/x/claude' })
      assert.deepEqual(processes.programsBelow(10), [])
      writeProcess(proc, { pid: 11, parent: 10, exe: '/x/node' })
      // The process is still in the listing, and its file is gone when it is read.
      rmSync(join(proc, '11/exe'))
      assert.deepEqual(processes.programsBelow(10), [])
    }],
    ['[R11-T20] the memory of a bot is that of its agent and everything below it', () => {
      const { processes } = tree({ pid: 10, memoryKb: 100 }, { pid: 11, parent: 10, memoryKb: 50 }, { pid: 12, parent: 11, residentKb: 30 })
      assert.deepEqual(processes.memoryOf([10]), [180 * 1024])
    }],
    ['[R11-T21] a process that ends while memory is read counts nothing', () => {
      const { processes } = tree({ pid: 10, memoryKb: 100 }, { pid: 11, parent: 10 })
      assert.deepEqual(processes.memoryOf([10]), [100 * 1024])
    }],
    ['[R11-T22] held bots are ended with one call of the CLI', async () => {
      let finish = (): void => {}
      const { invoker, calls } = aCli((argv) => (argv[0] === 'setup' ? new Promise((resolve) => { finish = () => resolve(answer([])) }) : allEnded(argv)))
      const lab = await new Lab(account, { endSessions: (ids) => invoker.endSessions(ids) }).begin()
      for (const id of [SID, TWO]) lab.write(id, lab.live())
      const writing = invoker.runSetup()
      await settled()
      await lab.directory.end([SID, TWO])
      assert.deepEqual(calls.map(({ argv }) => argv), [['setup'], ['sessions', 'end', SID, TWO, '--yes', '--json']])
      finish()
      await writing
    }],
    ['[R11-T23] only ids go to the CLI, each once, and nothing when there is none', async () => {
      const { lab, calls } = await endLab(account)
      lab.write(SID, lab.live({ name: 'planner: x' }))
      await lab.directory.end([SID, SID])
      await lab.directory.end([])
      assert.deepEqual(calls.map(({ argv }) => argv), [['sessions', 'end', SID, '--yes', '--json']])
    }],
    ['[R11-T24] what the app holds is ended by the app', () => {
      const { options, calls } = OFF_THEN_ENDS()
      return withStarts(account, options, async (start) => {
        const planner = (await start.start({ attachment: STOCK_ALERTS })).session
        const shell = await start.lab.directory.spawn({ agentType: 'shell', cwd: start.lab.root })
        start.lab.write(SID, start.lab.live())
        await start.lab.directory.end([SID, planner.id, shell.id])
        assert.deepEqual(calls.map(({ argv }) => argv.slice(2, -2)), [[SID]])
        assert.deepEqual(start.terminals.map(({ signals }) => signals), [['SIGHUP'], ['SIGHUP']])
        assert.deepEqual(await start.registry.list(), [])
      })
    }],
    ['[R11-T25] the time a call may take grows with every eight bots', async () => {
      const { lab, calls } = await endLab(account)
      const ids = Array.from({ length: 9 }, (_, index) => `b${index}`)
      for (const id of ids) lab.write(id, lab.live())
      await lab.directory.end(ids.slice(0, 1))
      await lab.directory.end(ids)
      assert.ok(calls[0].timeoutMs >= 11 * SECOND && calls[1].timeoutMs >= 22 * SECOND, JSON.stringify(calls))
    }],
    ['[R11-T26] a bot that did not end is told with the CLI\'s reason, the others are ended', async () => {
      const { lab } = await endLab(account, () => answer([
        { id: SID, how: 'ended' }, { id: TWO, how: 'forced' }, { id: THREE, how: 'failed', reason: 'planner: x did not end' }
      ]))
      for (const id of [SID, TWO, THREE]) lab.write(id, lab.live())
      assert.deepEqual(await lab.directory.end([SID, TWO, THREE]), [
        { id: SID, reason: null }, { id: TWO, reason: null }, { id: THREE, reason: 'planner: x did not end' }
      ])
    }],
    ['[R11-T27] a failure for a bot whose record says that it ended is no failure', async () => {
      const { lab } = await endLab(account, () => {
        lab.put(SID, { ended: ENDED })
        return answer([{ id: SID, how: 'failed', reason: 'planner: x has already ended' }])
      })
      lab.write(SID, lab.live())
      assert.deepEqual(await lab.directory.end([SID]), [{ id: SID, reason: null }])
    }],
    ['[R11-T28] a call that is cut off is judged by the records', async () => {
      const { lab } = await endLab(account, () => {
        lab.put(SID, { ended: ENDED })
        return { stdout: '', stderr: '', exitCode: -1, timedOut: true }
      })
      for (const id of [SID, TWO]) lab.write(id, lab.live())
      const [one, two] = await lab.directory.end([SID, TWO])
      assert.equal(one.reason, null)
      assert.ok(two.reason)
    }],
    ['[R11-T29] a bot that is not connected is never passed to the CLI', async () => {
      const { lab, calls } = await endLab(account)
      lab.write(SID, { ...lab.live(), connection: 'not_connected', helper: null })
      const [{ reason }] = await lab.directory.end([SID])
      assert.ok(reason)
      assert.deepEqual(calls, [])
    }],
    ['[R11-T30] views close only for an end that came from the app', async () => {
      const { lab, removed } = await endLab(account, (argv) => {
        lab.write(SID, { ended: ENDED })
        return allEnded(argv)
      })
      for (const id of [SID, TWO]) lab.write(id, lab.live())
      await lab.directory.end([SID])
      lab.write(TWO, { ended: { ...ENDED, cause: 'exit' } })
      await lab.clock.advance(SECOND)
      assert.deepEqual(removed, [SID])
    }],
    ['[R11-T31] a bot is reopened by the CLI in a hidden terminal, as a started session', () => withStarts(account, {}, async (start) => {
      const before = { ...process.env }
      Object.assign(process.env, { CFAB_SESSIONS_RECORD: 'off', CFAB_SESSION_ID: 'abc' })
      try {
        anEndedBot(start)
        await reopen(start)
      } finally {
        for (const name of ['CFAB_SESSIONS_RECORD', 'CFAB_SESSION_ID']) {
          if (before[name] === undefined) delete process.env[name]
          else process.env[name] = before[name]
        }
      }
      assert.deepEqual(start.terminal.command, ['/opt/app/cfab', 'sessions', 'open', SID])
      assert.deepEqual(['CFAB_SESSIONS_RECORD', 'CFAB_SESSION_ID'].filter((name) => name in start.terminal.env), [])
    })],
    ['[R11-T32] reopening answers when the record runs again', () => withStarts(account, {}, async (start) => {
      anEndedBot(start)
      const reopening = await reopen(start)
      await start.lab.clock.advance(3 * SECOND)
      assert.equal(reopening.isAnswered, false)
      runsAgain(start)
      await start.lab.clock.advance(3 * SECOND)
      assert.equal(reopening.answer?.session?.id, SID)
      assert.equal(reopening.answer?.session?.look, 'resting')
      assert.equal(reopening.answer?.reason, undefined)
    })],
    ['[R11-T33] a refused reopening gives the CLI\'s reason', () => withStarts(account, {}, async (start) => {
      anEndedBot(start)
      const reopening = await reopen(start)
      start.terminal.say('planner: x is running already\r\n')
      start.terminal.end(1)
      await wait()
      assert.deepEqual(reopening.answer, { id: SID, reason: 'planner: x is running already' })
    })],
    ['[R11-T34] an agent that ends at once is told with its last line, and does not come back as a bot that needs the user', () => withStarts(account, {}, async (start) => {
      const { answer: answered } = await stopsAtOnce(start)
      assert.equal(answered?.reason, 'The agent did not start again: No conversation found')
      const [bot] = [...await start.lab.directory.list(), ...await start.lab.directory.listEnded()]
      assert.deepEqual([bot.need, bot.look], [null, 'ended'])
    })],
    ['[R11-T35] the last line of the agent is kept nowhere', () => withStarts(account, {}, async (start) => {
      const said: string[] = []
      const real = { ...console }
      for (const name of ['log', 'info', 'warn', 'error', 'debug'] as const) console[name] = (...given: unknown[]) => void said.push(given.map(String).join(' '))
      try {
        await stopsAtOnce(start)
      } finally {
        Object.assign(console, real)
      }
      assert.doesNotMatch([...textsBelow(start.lab.root), ...said].join('\n'), /No conversation found/)
    })],
    ['[R11-T36] a bot without a known conversation is not reopened', () => withStarts(account, {}, async (start) => {
      anEndedBot(start, { conversation: null })
      const reopening = await reopen(start)
      assert.ok(reopening.answer?.reason)
      assert.equal(start.terminals.length, 0)
    })],
    ['[R11-T37] start options are told when a bot comes back with them', () => {
      assert.equal(startedAgainText({ args: ['--permission-mode', 'plan'], env: {} }), 'Started again with: --permission-mode plan')
      assert.equal(startedAgainText({ args: [], env: {} }), null)
    }],
    ['[R11-T38] reopening the same bot twice at once starts it once', () => withStarts(account, {}, async (start) => {
      anEndedBot(start)
      await reopen(start)
      await reopen(start)
      assert.equal(start.terminals.length, 1)
    })],
    ['[R11-T39] no screen can kill without asking', () => {
      const channels = Object.entries(IPC_CHANNELS).flat().filter((name) => name.toLowerCase().startsWith('sessions'))
      assert.ok(channels.length > 0)
      assert.deepEqual(channels.filter((name) => /kill/i.test(name)), [])
    }]
  ]
}

