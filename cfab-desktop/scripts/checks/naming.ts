import assert from 'node:assert/strict'
import { CliInvoker } from '../../src/main/cli/CliInvoker'
import { callEnvironment, type SpawnResult } from '../../src/main/cli/spawn'
import { botOfRecord, parseRecord } from '../../src/main/sessions/held/record'
import type { AgentLaunchPreparation } from '../../src/shared/agentLaunch'
import { agentLaunchDialogKeyAction, initialAgentLaunchForm, preparedAgain, switchAgentClient } from '../../src/shared/agentLaunchForm'
import { goBackLine, renameStep } from '../../src/shared/bots/botText'
import { crewGroups } from '../../src/shared/bots/crew'
import { DEFAULT_SETTINGS, type SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, settled, wait } from './doubles'
import { aRecord, CONTEXT, MINUTE, RULES, SECOND, SID, STORE, T0 } from './fixtures'
import { aNoticeLab, waits, WORKING } from './notifications'
import type { Definition } from './runner'
import { putFile, withStarts, type StartLab, type StartOptions } from './startLab'

const NAMED = { name: 'Cart bot', given_name: null, cfab_name: { name: 'Cart bot', over: null } }
const CART_SYNC = { type: 'feature' as const, ref: 'checkout-v2/cart-sync' }
const REFUSED = 'a name needs at least one visible character'
const YES: SpawnResult = { stdout: '{"ok": true, "verb": "sessions rename", "post_cascade": {}}', stderr: '', exitCode: 0 }
const NO: SpawnResult = { stdout: JSON.stringify({ ok: false, verb: 'sessions rename', error: { code: 'PRECONDITION_ERROR', message: REFUSED } }), stderr: '', exitCode: 1 }

const nameWithout = (over: Record<string, unknown>): string | null => botOfRecord(aRecord(over), CONTEXT).nameWithout
const shown = async (lab: Lab, id = SID): Promise<SessionInfo> => {
  const bot = (await lab.directory.list()).find((each) => each.id === id)
  assert.ok(bot, `${id} is not in the list`)
  return bot
}
const nameOf = async (lab: Lab, id = SID): Promise<string> => (await shown(lab, id)).name

/** An account whose helper is switched off, so the app holds every agent itself. */
const OFF: StartOptions['prepare'] = (_, root) => putFile(`${root}/c/cfab/sessions.off`)

interface Naming { calls: [string, string | null][]; options: StartOptions; lab: { now?: StartLab } }

/** Names a bot after *ms*, by swapping its record as the command does, or refuses. */
function namingAfter(ms: number, refusal: string | null = null): Naming {
  const made: Naming = { calls: [], lab: {}, options: {} }
  made.options.lab = {
    renameSession: (id, name) => {
      made.calls.push([id, name])
      const { lab } = made.lab.now as StartLab
      return new Promise((resolve) => lab.clock.after(ms, () => {
        if (refusal === null) lab.write(id, { ...lab.store.get(id), ...NAMED, revision: 9 })
        resolve(refusal)
      }))
    }
  }
  return made
}

async function startNamed(start: StartLab, naming: Naming, name: string): ReturnType<StartLab['start']> {
  naming.lab.now = start
  return start.start({ name })
}

async function pass(start: StartLab, ms: number): Promise<void> {
  await start.lab.clock.advance(ms)
  await wait()
}

function preparation(over: Partial<AgentLaunchPreparation['context']> = {}): AgentLaunchPreparation {
  const available = { available: true }
  return {
    launchRequestId: 'r-1', contextGeneration: 'g', settingsRevision: 1,
    launchSettings: { ...DEFAULT_SETTINGS.agentLaunch, enabledClients: 'all' },
    availability: { claude: available, codex: available, agy: available },
    context: { agentType: 'planner', intent: { kind: 'none' }, cwd: '/w/storefront', ...over }
  }
}

/** What the form of a restart begins with, for an agent the app holds that has been renamed to *name*. */
async function restartName(start: StartLab, name?: string): Promise<string> {
  const { session } = await start.start({ attachment: CART_SYNC })
  if (name) await start.lab.directory.rename(session.id, name)
  const again = await start.coordinator.prepare(1, { flowId: `again-${session.id}`, source: { kind: 'restart', sessionId: session.id } })
  return initialAgentLaunchForm(again).name ?? 'none'
}

export function namingChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R23-T10] a record whose cfab_name has the wrong kind is unreadable', () => {
      const cases = RULES.records.filter((each) => each.case.includes('CFAB name'))
      assert.equal(cases.length, 4)
      for (const each of cases) assert.equal(parseRecord(each.text, SID) !== null, each.answer !== null, each.case)
    }],
    ['[R23-T26] the app knows the name a bot would go back to', () => withStarts(account, { prepare: OFF }, async (start) => {
      assert.deepEqual([
        nameWithout({ given_name: 'Checkout', cfab_name: { name: 'Cart bot', over: 'Checkout' } }),
        nameWithout({ given_name: null, cfab_name: { name: 'Cart bot', over: null } }),
        nameWithout({ given_name: 'New', cfab_name: { name: 'Cart bot', over: 'Alpha' } }),
        nameWithout({})
      ], ['Checkout', 'planner: stock-alerts', null, null])
      const { session } = await start.start({ attachment: CART_SYNC })
      await start.lab.directory.rename(session.id, 'Cart bot')
      assert.equal((await shown(start.lab, session.id)).nameWithout, 'planner: cart-sync')
    })],
    ['[R23-T27] the dialog renames only what was changed', () => {
      const bot = { name: 'Cart bot', nameWithout: 'planner: cart-sync' }
      assert.deepEqual(['Cart bot', 'Cart bot 2', '', '   '].map((typed) => renameStep(bot, typed)),
        [{ do: 'close' }, { do: 'rename', name: 'Cart bot 2' }, { do: 'take-away' }, { do: 'take-away' }])
    }],
    ['[R23-T28] an empty field cannot be sent when there is no name to take away', () => {
      const bot = { name: 'planner: cart-sync', nameWithout: null }
      assert.deepEqual(['', '   ', 'planner: cart-sync'].map((typed) => renameStep(bot, typed).do), ['nothing', 'nothing', 'close'])
    }],
    ['[R23-T29] the line below the field is there only when the name can be taken away', () => {
      assert.deepEqual([goBackLine({ nameWithout: 'planner: cart-sync' }), goBackLine({ nameWithout: null })],
        ['Leave it empty to go back to planner: cart-sync.', null])
    }],
    ['[R23-T30] the app runs the command with the id and the name as one argument', async () => {
      const calls: string[][] = []
      const environments: (string | undefined)[] = []
      const cli = new CliInvoker({
        getCfabDir: async () => STORE,
        spawn: (argv, options) => {
          calls.push(argv)
          environments.push(callEnvironment({ HOME: '/h' }, options ?? {}).CFAB_SESSIONS_RECORD)
          return argv[0] === 'setup' ? new Promise(() => {}) : Promise.resolve(YES)
        }
      })
      const lab = await new Lab(account, { renameSession: (id, name) => cli.renameSession(id, name) }).begin()
      lab.write(SID, lab.live())
      void cli.runSetup()
      await settled()
      await lab.directory.rename(SID, '-x $(date) cart')
      await lab.directory.rename(SID, null)
      assert.deepEqual(calls.slice(1), [
        ['sessions', 'rename', '--json', '--', SID, '-x $(date) cart'],
        ['sessions', 'rename', '--none', '--json', SID]
      ])
      assert.deepEqual(environments, ['off', 'off', 'off'])
    }],
    ['[R23-T31] a refused name answers with the reason', async () => {
      const cli = new CliInvoker({ getCfabDir: async () => STORE, spawn: async () => NO })
      const lab = await new Lab(account, { renameSession: (id, name) => cli.renameSession(id, name) }).begin()
      lab.write(SID, lab.live())
      assert.equal(await lab.directory.rename(SID, 'x'), REFUSED)
      assert.equal(await nameOf(lab), 'planner: stock-alerts')
    }],
    ['[R23-T32] a bot the app holds without a record is named in the app only', () => withStarts(account, {}, async (start) => {
      const { session } = await start.start({ client: 'codex', attachment: CART_SYNC })
      const names = []
      for (const name of ['Cart bot', null]) {
        assert.equal(await start.lab.directory.rename(session.id, name), null)
        names.push(await nameOf(start.lab, session.id))
      }
      assert.deepEqual(names, ['Cart bot', 'planner: cart-sync'])
    })],
    ['[R23-T33] a name given to a bot of the app goes to its record once', async () => {
      const naming = namingAfter(SECOND)
      await withStarts(account, { ...naming.options, prepare: OFF }, async (start) => {
        naming.lab.now = start
        const { session } = await start.start({ attachment: CART_SYNC })
        await start.lab.directory.rename(session.id, 'Cart bot')
        const { pid } = start.terminal
        const own = { connection: 'not_connected', helper: null, agent: { name: 'claude', pid, start: pid, boot: 'boot-a' } }
        start.lab.write(SID, own)
        await pass(start, 2 * SECOND)
        assert.equal(await nameOf(start.lab, session.id), 'Cart bot')
        start.lab.write(SID, { ...own, name: 'Checkout', given_name: 'Checkout', cfab_name: null, revision: 10 })
        await pass(start, MINUTE)
        assert.deepEqual(naming.calls, [[SID, 'Cart bot']])
        assert.equal(await nameOf(start.lab, session.id), 'Checkout')
      })
    }],
    ['[R23-T34] a start with a name gives it once the record is there and before it answers', async () => {
      const naming = namingAfter(SECOND)
      await withStarts(account, naming.options, async (start) => {
        const commit = await startNamed(start, naming, 'Cart bot')
        assert.deepEqual(naming.calls, [])
        start.record(SID, start.terminal.pid)
        await pass(start, SECOND / 2)
        assert.deepEqual([naming.calls, commit.isAnswered], [[[SID, 'Cart bot']], false])
        await pass(start, SECOND)
        assert.equal(commit.session.name, 'Cart bot')
        assert.ok(!start.terminal.command.join(' ').includes('Cart bot'))
      })
    }],
    ['[R23-T35] no other name is shown between the start and the naming', async () => {
      const naming = namingAfter(3 * SECOND)
      await withStarts(account, naming.options, async (start) => {
        await startNamed(start, naming, 'Cart bot')
        start.record(SID, start.terminal.pid)
        const names = new Set([await nameOf(start.lab)])
        for (let step = 0; step < 8; step += 1) {
          await pass(start, SECOND / 2)
          names.add(await nameOf(start.lab))
        }
        assert.deepEqual([...names], ['Cart bot'])
      })
    }],
    ['[R23-T36] a name that is refused or late does not stop the start', async () => {
      const refused = namingAfter(SECOND, 'the record is in use')
      await withStarts(account, refused.options, async (start) => {
        const commit = await startNamed(start, refused, 'Cart bot')
        start.record(SID, start.terminal.pid)
        await pass(start, 2 * SECOND)
        assert.notEqual(commit.session.look, 'ended')
        assert.equal(commit.session.launchWarnings?.[0], 'The name could not be given: the record is in use')
      })
      const late = namingAfter(6 * SECOND)
      await withStarts(account, late.options, async (start) => {
        const commit = await startNamed(start, late, 'Cart bot')
        start.record(SID, start.terminal.pid)
        await pass(start, 4.8 * SECOND)
        assert.equal(commit.isAnswered, false)
        await pass(start, 0.4 * SECOND)
        assert.notEqual(commit.session.look, 'ended')
        assert.match(commit.session.launchWarnings?.[0] ?? '', /^The name could not be given: ./)
      })
    }],
    ['[R23-T37] a name that arrives after the start gave up is shown all the same', async () => {
      const late = namingAfter(6 * SECOND)
      await withStarts(account, late.options, async (start) => {
        const commit = await startNamed(start, late, 'Cart bot')
        start.record(SID, start.terminal.pid)
        await pass(start, 5.5 * SECOND)
        assert.deepEqual([commit.session.name, await nameOf(start.lab)], ['planner: stock-alerts', 'planner: stock-alerts'])
        await pass(start, SECOND)
        assert.equal(await nameOf(start.lab), 'Cart bot')
      })
    }],
    ['[R23-T38] a start without a name runs no naming', async () => {
      for (const name of ['', '   ']) {
        const naming = namingAfter(0)
        await withStarts(account, naming.options, async (start) => {
          const commit = await startNamed(start, naming, name)
          start.record(SID, start.terminal.pid)
          await pass(start, SECOND)
          assert.equal(commit.session.name, 'planner: stock-alerts')
          assert.deepEqual(naming.calls, [])
        })
      }
    }],
    ['[R23-T39] what was typed as a name survives a change of client and a new review', () => {
      const typed = { ...initialAgentLaunchForm(preparation()), name: 'Cart bot' }
      const switched = switchAgentClient(typed, 'codex', preparation())
      const again = preparedAgain({ ...switched, error: 'no', needsNewPreparation: true })
      assert.deepEqual([switched.client, switched.name, again.name, again.needsNewPreparation], ['codex', 'Cart bot', 'Cart bot', false])
    }],
    ['[R23-T40] only a restart begins with a name, and only with one the user gave', () => withStarts(account, { prepare: OFF }, async (start) => {
      assert.deepEqual([await restartName(start, 'Cart bot'), await restartName(start), initialAgentLaunchForm(preparation()).name], ['Cart bot', '', ''])
    })],
    ['[R23-T41] Enter in the name field starts the bot, but not while a word is being composed', () => {
      const enter = { key: 'Enter', committing: false, canSubmit: true, interactiveTarget: true, isNameField: true }
      assert.deepEqual([false, true].map((composing) => agentLaunchDialogKeyAction({ ...enter, composing })), ['submit', 'none'])
    }],
    ['[R23-T42] the same request with another name is refused', async () => {
      const naming = namingAfter(0)
      await withStarts(account, naming.options, async (start) => {
        naming.lab.now = start
        const request = await start.prepare()
        const first = start.coordinator.commit(1, start.commitArgs(request, { name: 'Cart bot' }))
        await wait()
        await assert.rejects(start.coordinator.commit(1, start.commitArgs(request, { name: 'Other' })), /different/)
        start.record(SID, start.terminal.pid)
        await pass(start, SECOND)
        assert.equal((await first).kind, 'created')
        assert.equal(start.terminals.length, 1)
      })
    }],
    ['[R23-T43] a new name moves no bot and raises no notification', async () => {
      const { lab, notices, say } = await aNoticeLab(account)
      await say(SID, { status: WORKING })
      const record = { ...lab.live(), status: waits('permission', T0 + SECOND), revision: 3 }
      lab.write(SID, record)
      await lab.clock.advance(SECOND)
      const before = await shown(lab)
      lab.sentAt.length = 0
      lab.write(SID, { ...record, ...NAMED, revision: 4 })
      await lab.clock.advance(SECOND)
      const after = await shown(lab)
      const kept = ({ look, need, since, place }: SessionInfo): unknown[] => [look, need, since, place]
      assert.equal(lab.sentAt.length, 1)
      assert.deepEqual([after.name, ...kept(after), crewGroups([after])[0].key], ['Cart bot', ...kept(before), crewGroups([before])[0].key])
      assert.deepEqual(notices.shown.map(({ isClosed }) => isClosed), [false])
    }]
  ]
}
