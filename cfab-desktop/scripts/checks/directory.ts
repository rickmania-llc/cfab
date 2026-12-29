import assert from 'node:assert/strict'
import { chmodSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statSync, symlinkSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { callEnvironment } from '../../src/main/cli/spawn'
import { CliInvoker } from '../../src/main/cli/CliInvoker'
import type { AgentCapabilityService } from '../../src/main/agents/AgentCapabilityService'
import { AgentLaunchCoordinator } from '../../src/main/sessions/AgentLaunchCoordinator'
import { madeName } from '../../src/shared/bots/appSessionName'
import { claudeSessionsFolder } from '../../src/main/sessions/BotDirectory'
import { systemClock } from '../../src/main/sessions/held/clock'
import { FolderWatch, systemWatch, type StartWatch } from '../../src/main/sessions/held/folderWatch'
import { SwitchWatch } from '../../src/main/sessions/held/switchWatch'
import { RecordStore, systemFiles } from '../../src/main/sessions/held/RecordStore'
import { SettlingRunner } from '../../src/main/sessions/held/settling'
import { byPlace, countBots } from '../../src/shared/bots/crew'
import { countsText, unreadableText, workText } from '../../src/shared/bots/botText'
import { DEFAULT_SETTINGS, type SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { HandClock, Lab, settled } from './doubles'
import { aBot, a_link, DAY, DESKTOP_ROOT, HOUR, MINUTE, SECOND, stamp, T0 } from './fixtures'
import { HandWindow } from './madeUpHelper'
import type { Definition } from './runner'

const ONE = '1111111111111111'
const TWO = '2222222222222222'
const THREE = '3333333333333333'
const NOW = T0 + MINUTE

const DONE = { stdout: '{"ok": true, "verb": "sessions"}', stderr: '', exitCode: 0 }

async function ids(lab: Lab): Promise<string[]> {
  return (await lab.directory.list()).map((bot) => bot.id)
}

function only(bots: SessionInfo[]): SessionInfo {
  assert.equal(bots.length, 1)
  return bots[0]
}

function ending(at: number, how = 'ended', cause = 'exit'): Record<string, unknown> {
  return { status: { state: 'ended', since: stamp(at) }, ended: { at: stamp(at), how, cause, exit_code: null, signal: null } }
}

/** Every file below a folder with its content and times. */
function snapshot(folder: string): string {
  return JSON.stringify(readdirSync(folder).sort().map((name) => {
    const { mtimeMs, ctimeMs } = statSync(join(folder, name))
    return [name, readFileSync(join(folder, name), 'utf8'), mtimeMs, ctimeMs]
  }))
}

export function directoryChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R1-T1] the records that are there at the start are listed', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live({ type: 'planner' }))
      lab.put(TWO, lab.live({ type: 'factory' }))
      await lab.begin()
      assert.deepEqual((await lab.directory.list()).map((bot) => [bot.id, bot.job]), [[ONE, 'planner'], [TWO, 'factory']])
    }],
    ['[R1-T2] a record written later appears without a refresh', async () => {
      const lab = await new Lab(account).begin()
      lab.write(ONE, lab.live())
      await lab.clock.advance(200)
      assert.equal(lab.sentAt.length, 1)
      assert.deepEqual(await ids(lab), [ONE])
    }],
    ['[R1-T3] a record written between the start of the watch and the first reading is not missed', async () => {
      const lab: Lab = new Lab(account, {
        files: { ...systemFiles, list: (folder) => {
          if (lab.watch.watched().includes(folder)) lab.write(ONE, lab.live())
          return systemFiles.list(folder)
        } }
      })
      lab.directory.start()
      assert.deepEqual(await ids(lab), [ONE])
    }],
    ['[R1-T4] a records folder that does not exist yet means no bots, and is noticed when it appears', async () => {
      const lab = await new Lab(account, { bare: true }).begin()
      assert.deepEqual(await ids(lab), [])
      for (const part of ['s', 's/cfab', 's/cfab/sessions', 's/cfab/sessions/records']) {
        mkdirSync(join(lab.root, part), { mode: 0o700 })
        lab.watch.tell(join(lab.root, part))
      }
      lab.write(ONE, lab.live())
      assert.deepEqual(await ids(lab), [ONE])
    }],
    ['[R1-T5] the app creates no folder where records are missing', async () => {
      const lab = new Lab(account, { bare: true })
      mkdirSync(join(lab.root, 's'))
      await lab.begin()
      await lab.directory.list()
      assert.deepEqual(readdirSync(join(lab.root, 's')), [])
    }],
    ['[R1-T6] a records folder that is removed and comes back is watched again', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live())
      await lab.begin()
      rmSync(lab.records, { recursive: true })
      lab.watch.tellRemoved(lab.records)
      mkdirSync(lab.records, { mode: 0o700 })
      lab.watch.tell(lab.records)
      lab.write(THREE, lab.live())
      assert.deepEqual(await ids(lab), [THREE])
    }],
    ['[R1-T7] dot files, lock files and other files are no records', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live())
      for (const name of [`${ONE}.lock`, `.${ONE}.json.ab12cd`, 'notes.txt']) writeFileSync(join(lab.records, name), 'x')
      await lab.begin()
      assert.deepEqual([await ids(lab), lab.store.unreadableCount()], [[ONE], 0])
    }],
    ['[R1-T8] a swapped-in file is read again', async () => {
      const lab = new Lab(account)
      const live = lab.live()
      lab.put(ONE, { ...live, status: { state: 'working', source: 'agent', since: stamp(T0) } })
      await lab.begin()
      lab.write(ONE, { ...live, status: { state: 'waiting', kind: 'permission', source: 'agent', since: stamp(T0) } })
      const bot = only(await lab.directory.list())
      assert.deepEqual([bot.look, bot.need], ['waiting', 'permission'])
    }],
    ['[R1-T9] two writes in quick succession give one event', async () => {
      const lab = new Lab(account)
      const live = lab.live()
      lab.put(ONE, live)
      await lab.begin()
      lab.write(ONE, { ...live, status: { state: 'working', source: 'agent', since: stamp(NOW) } })
      await lab.clock.advance(20)
      lab.write(ONE, { ...live, status: { state: 'waiting', kind: 'question', source: 'agent', since: stamp(NOW) } })
      await lab.clock.advance(100)
      assert.equal(lab.sentAt.length, 1)
      assert.equal(only(await lab.directory.list()).need, 'question')
    }],
    ['[R1-T10] the last change of a burst is never swallowed', async () => {
      const lab = new Lab(account)
      const live = lab.live()
      lab.put(ONE, live)
      await lab.begin()
      let shown = ''
      for (let step = 1; step <= 10; step += 1) {
        lab.write(ONE, { ...live, name: step === 10 ? 'Cart bot' : `Name ${step}` })
        await lab.clock.advance(30)
      }
      await lab.clock.advance(200)
      shown = only(await lab.directory.list()).name
      assert.equal(shown, 'Cart bot')
      assert.ok(lab.sentAt.length > 1)
      assert.ok(lab.sentAt[lab.sentAt.length - 1] >= NOW + 200 + 270, 'an event after the last write')
      lab.sentAt.slice(1).forEach((at, index) => assert.ok(at - lab.sentAt[index] >= 100, `${at - lab.sentAt[index]} ms apart`))
    }],
    ['[R1-T11] an error of the watch reads the whole folder again', async () => {
      const lab = await new Lab(account).begin()
      lab.put(ONE, lab.live())
      assert.deepEqual(await ids(lab), [])
      lab.watch.fail(lab.records)
      assert.deepEqual(await ids(lab), [ONE])
    }],
    ['[R1-T12] a window that gets the focus reads the whole folder again', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live())
      await lab.begin()
      rmSync(lab.path(ONE))
      assert.deepEqual(await ids(lab), [ONE])
      lab.directory.windowFocused(new HandWindow().contents)
      assert.deepEqual(await ids(lab), [])
    }],
    ['[R1-T13] a folder that is open to others is not read, and the reason names it', async () => {
      for (const part of ['s/cfab/sessions', 's/cfab/sessions/records']) {
        const lab = new Lab(account)
        lab.put(ONE, lab.live())
        chmodSync(join(lab.root, part), 0o755)
        await lab.begin()
        assert.deepEqual(await ids(lab), [])
        assert.equal(lab.store.refusedBecause(), `${join(lab.root, part)} is open to other users`)
      }
      const lab = new Lab(account)
      lab.put(ONE, lab.live())
      renameSync(lab.records, `${lab.records}-real`)
      symlinkSync(`${lab.records}-real`, lab.records)
      await lab.begin()
      assert.deepEqual(await ids(lab), [])
      assert.equal(lab.store.refusedBecause(), `${lab.records} is a symbolic link`)
    }],
    ['[R1-T14] one unreadable record is counted and hides no other', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live())
      lab.put(TWO, 'no JSON')
      lab.put(THREE, lab.live())
      await lab.begin()
      assert.deepEqual(await ids(lab), [ONE, THREE])
      assert.equal(unreadableText(lab.store.unreadableCount()), '1 session record could not be read. cfab doctor says more.')
    }],
    ['[R1-T15] the number of unreadable records follows the files', async () => {
      const lab = new Lab(account)
      lab.put(ONE, 'no JSON')
      lab.put(TWO, 'no JSON')
      await lab.begin()
      assert.equal(unreadableText(lab.store.unreadableCount()), '2 session records could not be read. cfab doctor says more.')
      lab.write(TWO, lab.live())
      assert.equal(unreadableText(lab.store.unreadableCount()), '1 session record could not be read. cfab doctor says more.')
    }],
    ['[R1-T16] a record that is removed between listing and reading is gone, not unreadable', async () => {
      const lab: Lab = new Lab(account, {
        files: { ...systemFiles, list: (folder) => {
          const names = systemFiles.list(folder)
          rmSync(lab.path(TWO), { force: true })
          return names
        } }
      })
      lab.put(ONE, lab.live())
      lab.put(TWO, lab.live())
      await lab.begin()
      assert.deepEqual([await ids(lab), lab.store.unreadableCount()], [[ONE], 0])
    }],
    ['[R1-T17] whole records are kept for what builds on them', async () => {
      const lab = new Lab(account)
      const earlier = [a_link({ feature: 'cart-sync' }), a_link({ feature: 'refunds' })]
      lab.put(ONE, lab.live({ link: a_link({ did: ['create-rd'] }), earlier_links: earlier }))
      await lab.begin()
      assert.deepEqual(lab.directory.record(ONE)?.earlier_links, earlier)
      assert.deepEqual(lab.directory.record(ONE)?.link?.did, ['create-rd'])
    }],
    ['[R1-T18] reading and listing write no record', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live())
      lab.put(TWO, lab.live())
      lab.put(THREE, ending(T0))
      const before = snapshot(lab.records)
      await lab.begin()
      await lab.directory.list()
      await lab.clock.advance(20 * SECOND)
      lab.directory.windowFocused(new HandWindow().contents)
      await lab.directory.listEnded()
      assert.equal(snapshot(lab.records), before)
    }],
    ['[R1-T19] a process that is gone is noticed without a change of a file', async () => {
      const lab = new Lab(account)
      const live = lab.live()
      lab.put(ONE, live)
      await lab.begin()
      await lab.clock.advance(15 * SECOND)
      assert.deepEqual([await ids(lab), lab.settles], [[ONE], 0])
      lab.end((live.helper as { pid: number }).pid)
      await lab.clock.advance(5 * SECOND)
      assert.deepEqual([await ids(lab), lab.settles], [[], 1])
    }],
    ['[R1-T20] processes are not looked up while no record says that one runs', async () => {
      const lab = new Lab(account)
      lab.put(ONE, ending(T0))
      lab.put(TWO, ending(T0 - HOUR))
      await lab.begin()
      const looks = lab.processes.looks
      await lab.clock.advance(60 * SECOND)
      assert.equal(lab.processes.looks, looks)
    }],
    ['[R1-T21] a gone process asks once for settling, not at every look', async () => {
      const lab = new Lab(account)
      const live = lab.live()
      lab.put(TWO, lab.live())
      lab.put(ONE, live)
      await lab.begin()
      await lab.clock.advance(10 * SECOND)
      lab.end((live.helper as { pid: number }).pid)
      for (let step = 0; step < 6; step += 1) {
        await lab.clock.advance(5 * SECOND)
        assert.deepEqual(await ids(lab), [TWO])
        lab.watch.tell(lab.path(ONE))
      }
      assert.equal(lab.settles, 1)
    }],
    ['[R1-T22] each reason leads to a settling call', async () => {
      const calls: string[][] = []
      const cli = new CliInvoker({
        getCfabDir: async () => '/h/.cfab',
        spawn: async (argv) => { calls.push(argv); return DONE }
      })
      const lab = new Lab(account, { settle: () => cli.settleSessions() })
      mkdirSync(lab.names, { recursive: true })
      const live = lab.live()
      lab.put(ONE, live)
      const reasons: (() => void)[] = [
        () => lab.directory.start(),
        () => { lab.end((live.helper as { pid: number }).pid); lab.watch.tell(lab.path(ONE)) },
        () => lab.directory.pageOpened(),
        () => lab.directory.windowFocused(new HandWindow().contents),
        () => lab.watch.tell(join(lab.names, '4242.json'))
      ]
      for (const [index, reason] of reasons.entries()) {
        reason()
        await lab.clock.advance(11 * SECOND)
        assert.equal(calls.length, index + 1, `reason ${index + 1}`)
      }
      for (const argv of calls) assert.deepEqual(argv, ['sessions', '--json'])
      assert.equal(claudeSessionsFolder({ env: { HOME: '/h', CLAUDE_CONFIG_DIR: '/h/cc' }, uid: 0 }), '/h/cc/sessions')
      assert.equal(claudeSessionsFolder({ env: { HOME: '/h' }, uid: 0 }), '/h/.claude/sessions')
    }],
    ['[R1-T23] settling calls run one at a time, at most one every 10 seconds, and a reason in between is not lost', async () => {
      const clock = new HandClock(0)
      const begins: number[] = []
      const runner = new SettlingRunner(() => new Promise<void>((resolve) => {
        begins.push(clock.now())
        clock.after(2 * SECOND, resolve)
      }), clock)
      runner.ask()
      for (const [at, reasons] of [[1, 1], [3, 1], [4, 1]]) {
        await clock.advance(at * SECOND - clock.now())
        for (let count = 0; count < reasons; count += 1) runner.ask()
      }
      await clock.advance(40 * SECOND)
      assert.deepEqual(begins, [0, 10 * SECOND])
    }],
    ['[R1-T24] a settling call that fails changes nothing and is tried at the next reason', async () => {
      let calls = 0
      const answers = [{ stdout: '', stderr: '', exitCode: 2 }, { stdout: '', stderr: '', exitCode: -1, timedOut: true }, DONE]
      const cli = new CliInvoker({ getCfabDir: async () => '/h/.cfab', spawn: async () => answers[Math.min(calls++, 2)] })
      const lab = new Lab(account, { settle: () => cli.settleSessions() })
      lab.put(ONE, lab.live())
      let unhandled = 0
      const count = (): void => { unhandled += 1 }
      process.on('unhandledRejection', count)
      lab.directory.start()
      await settled()
      for (const expected of [1, 2, 3]) {
        assert.deepEqual([await ids(lab), calls], [[ONE], expected])
        await lab.clock.advance(10 * SECOND)
        lab.directory.pageOpened()
        await settled()
      }
      process.off('unhandledRejection', count)
      assert.equal(unhandled, 0)
    }],
    ['[R1-T25] settling does not wait for the write queue', async () => {
      const begun: string[] = []
      const cli = new CliInvoker({
        getCfabDir: async () => '/h/.cfab',
        spawn: (argv) => {
          begun.push(argv[0])
          return argv[0] === 'setup' ? new Promise(() => {}) : Promise.resolve(DONE)
        }
      })
      void cli.runSetup()
      await settled()
      await cli.settleSessions()
      assert.deepEqual(begun, ['setup', 'sessions'])
    }],
    ['[R1-T26] the folder of Claude Code\'s sessions is looked for again when it was missing', async () => {
      const lab = await new Lab(account).begin()
      await lab.clock.advance(20 * SECOND)
      mkdirSync(lab.names, { recursive: true })
      lab.directory.pageOpened()
      await lab.clock.advance(20 * SECOND)
      assert.equal(lab.settles, 1)
      lab.watch.tell(join(lab.names, '4242.json'))
      await settled()
      assert.equal(lab.settles, 2)
    }],
    ['[R1-T27] nothing in Claude Code\'s folder is read', async () => {
      const lab = new Lab(account)
      mkdirSync(lab.names, { recursive: true })
      const file = join(lab.names, '4242.json')
      writeFileSync(file, 'x', { mode: 0o000 })
      const before = statSync(file).atimeMs
      await lab.begin()
      await lab.clock.advance(20 * SECOND)
      lab.watch.tell(file)
      await settled()
      assert.deepEqual([lab.settles, statSync(file).atimeMs], [1, before])
      const sources = ['BotDirectory.ts', 'held/folderWatch.ts'].map((name) =>
        readFileSync(join(DESKTOP_ROOT, 'src/main/sessions', name), 'utf8'))
      for (const source of sources) assert.doesNotMatch(source, /readFile|openSync|createReadStream/)
    }],
    ['[R1-T28] list and listEnded share the records between them', async () => {
      const lab = new Lab(account)
      const [running, old, recent, crashed] = [ONE, TWO, THREE, '4444444444444444']
      lab.put(running, lab.live())
      lab.put(old, ending(NOW - 2 * DAY))
      lab.put(recent, ending(NOW - DAY))
      lab.put(crashed, ending(NOW - HOUR, 'unexpected', 'crash'))
      await lab.begin()
      assert.deepEqual((await ids(lab)).sort(), [running, crashed])
      assert.deepEqual((await lab.directory.listEnded()).map((bot) => bot.id), [recent, old])
    }],
    ['[R1-T29] a session without a helper is a bot that is not connected', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live({ connection: 'not_connected', helper: null, windows: null }))
      await lab.begin()
      const bot = only(await lab.directory.list())
      assert.deepEqual([bot.hold, bot.state, bot.openElsewhere], ['none', 'not-connected', 1])
    }],
    ['[R1-T30] two running bots with one conversation are both marked', async () => {
      const lab = new Lab(account)
      const conversation = { id: 'c-1', earlier: [] }
      const none = { id: null, earlier: [] }
      const agy = lab.live({ conversation })
      lab.put(ONE, lab.live({ conversation }))
      lab.put(TWO, lab.live({ conversation }))
      lab.put(THREE, { ...agy, agent: { ...(agy.agent as object), name: 'agy' } })
      lab.put('4444444444444444', { ...ending(T0), conversation })
      lab.put('5555555555555555', lab.live({ conversation: none }))
      lab.put('6666666666666666', lab.live({ conversation: none }))
      await lab.begin()
      const all = [...await lab.directory.list(), ...await lab.directory.listEnded()]
      assert.equal(all.length, 6)
      assert.deepEqual(Object.fromEntries(all.map((bot) => [bot.id[0], bot.sameConversation])),
        { 1: [TWO], 2: [ONE], 3: [], 4: [], 5: [], 6: [] })
    }],
    ['[R1-T31] the app\'s own views are not counted as open elsewhere', async () => {
      const lab = new Lab(account, { ownWindows: () => 2 })
      lab.put(ONE, lab.live({ windows: { open: 3 } }))
      await lab.begin()
      assert.equal(only(await lab.directory.list()).openElsewhere, 1)
    }],
    ['[R1-T32] a record that is a moment behind never gives a number below zero', async () => {
      const lab = new Lab(account, { ownWindows: () => 2 })
      lab.put(ONE, lab.live({ windows: { open: 1 } }))
      await lab.begin()
      assert.equal(only(await lab.directory.list()).openElsewhere, 0)
    }],
    ['[R1-T33] an agent the app holds is a bot with the job it was started for', async () => {
      const attachment = { type: 'feature', ref: 'store-ops/stock-alerts' } as const
      const session = aBot({
        hold: 'app', client: 'codex', statusFrom: 'app', attachment, name: madeName('planner', 'codex', attachment, '/w/storefront')
      })
      const lab = await new Lab(account, { sessions: [session] }).begin()
      const bot = only(await lab.directory.list())
      assert.deepEqual([bot.hold, bot.job, bot.client, bot.statusFrom, bot.name],
        ['app', 'planner', 'codex', 'app', 'planner: stock-alerts'])
    }],
    ['[R1-T34] a bot without a job shows its folder as its work', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live({ type: null, link: null, name: null, folder: '/w/storefront' }))
      await lab.begin()
      const bot = only(await lab.directory.list())
      assert.deepEqual([bot.name, bot.job, workText(bot)], ['claude: storefront', null, 'storefront'])
    }],
    ['[R1-T35] a plain shell is listed, is no bot and is not counted', async () => {
      const shell = aBot({
        id: 'shell-1', agentType: 'shell', job: null, hold: 'app', client: undefined, statusFrom: 'app', state: 'waiting-for-input',
        name: madeName('shell', undefined, undefined, '/w/storefront')
      })
      const lab = new Lab(account, { sessions: [shell] })
      lab.put(ONE, lab.live({ status: { state: 'working', source: 'agent', since: stamp(T0) } }))
      await lab.begin()
      const all = await lab.directory.list()
      const listed = all.find((session) => session.id === 'shell-1')
      assert.deepEqual([listed?.job, listed?.agentType, listed?.name, listed?.need], [null, 'shell', 'storefront', null])
      assert.equal(countsText(countBots(all)), '1 bot')
    }],
    ['[R1-T36] the status bar says how many bots there are and how many need the user', () => {
      assert.deepEqual([{ bots: 7, needYou: 2 }, { bots: 7, needYou: 0 }, { bots: 1, needYou: 1 }].map(countsText),
        ['7 bots, 2 need you', '7 bots', '1 bot, 1 needs you'])
    }],
    ['[R1-T37] a record that changes in nothing a screen shows sends no event', async () => {
      let own = 0
      const lab = new Lab(account, { ownWindows: () => own })
      const live = lab.live()
      lab.put(ONE, { ...live, windows: { open: 1 } })
      await lab.begin()
      own = 1
      lab.write(ONE, { ...live, revision: 9, updated_at: stamp(NOW), windows: { open: 2 } })
      await lab.clock.advance(SECOND)
      assert.equal(lab.sentAt.length, 0)
    }],
    ['[R1-T38] a quiet bot is announced when it reaches its limit, though no file changed', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live({ status: { state: 'idle', source: 'screen', since: stamp(NOW - 10 * SECOND) } }))
      await lab.begin()
      assert.equal(only(await lab.directory.list()).need, null)
      await lab.clock.advance(5 * SECOND)
      assert.equal(lab.sentAt.length, 1)
      assert.equal(only(await lab.directory.list()).need, 'quiet')
    }],
    ['[R1-T39] bots that registered in the same second keep one order', () => {
      const one = aBot({ id: 'aaaaaaaaaaaaaaaa', place: T0 })
      const other = aBot({ id: 'bbbbbbbbbbbbbbbb', place: T0 })
      for (const order of [[one, other], [other, one]]) {
        assert.deepEqual(order.sort(byPlace).map((bot) => bot.id), [one.id, other.id])
      }
    }],
    ['[R1-T40] the store\'s changes tell what a bot does since it began to work', async () => {
      const lab = new Lab(account)
      const began = NOW + MINUTE
      lab.put(ONE, lab.live({
        link: a_link({ feature: 'cart-sync' }), status: { state: 'working', source: 'agent', since: stamp(began) }
      }))
      await lab.begin()
      const change = { at: 0, entityRef: { kind: 'feature' as const, id: 'cart-sync', parents: ['store-ops'] } }
      lab.directory.correlateActivity(change as never)
      assert.equal(only(await lab.directory.list()).lastActivity, '')
      await lab.clock.advance(2 * MINUTE)
      lab.directory.correlateActivity(change as never)
      assert.match(only(await lab.directory.list()).lastActivity, /cart-sync/)
    }],
    ['[R1-T41] restarting is refused for a bot the app does not hold', async () => {
      const lab = new Lab(account, { sessions: [aBot({ id: 'app-1', hold: 'app', state: 'exited', cwd: account.root })] })
      lab.put(ONE, lab.live())
      await lab.begin()
      let started = 0
      const coordinator = new AgentLaunchCoordinator({
        settingsStore: { get: async () => structuredClone(DEFAULT_SETTINGS), set: async () => structuredClone(DEFAULT_SETTINGS) },
        capabilityService: { availability: async () => ({ available: true }) } as unknown as AgentCapabilityService,
        sessionRegistry: {
          list: () => lab.directory.list(),
          createAgentSession: async () => { started += 1; throw new Error('not expected') },
          setLaunchDefaultsSave: () => {}
        }
      })
      await assert.rejects(coordinator.prepare(7, { flowId: 'a', source: { kind: 'restart', sessionId: ONE } }), /only an agent that the app holds/i)
      const prepared = await coordinator.prepare(7, { flowId: 'b', source: { kind: 'restart', sessionId: 'app-1' } })
      assert.equal(prepared.context.restartSourceSessionId, 'app-1')
      assert.equal(started, 0)
    }],
    ['[R1-T42] the app\'s own calls of cfab never register a session', async () => {
      const options: Parameters<typeof callEnvironment>[1][] = [{ cfabDir: '/h/.cfab' }, { cfabDir: '/h/.cfab', env: { CFAB_SESSIONS_RECORD: 'on' } }, {}]
      for (const env of [{ HOME: '/h' }, { HOME: '/h', CFAB_SESSIONS_RECORD: 'on' }]) {
        for (const each of options) assert.equal(callEnvironment(env, each).CFAB_SESSIONS_RECORD, 'off')
      }
      const source = readFileSync(join(DESKTOP_ROOT, 'src/main/cli/spawn.ts'), 'utf8')
      assert.match(source, /env: callEnvironment\(process\.env, options\)/)
    }],
    ['the watch of the system tells of a record, of a removed folder and of a new one', async () => {
      const root = new Lab(account).root
      const folder = join(root, 'watched/records')
      mkdirSync(folder, { recursive: true })
      const names: string[] = []
      let whole = 0
      const watch = new FolderWatch(folder, systemWatch, systemClock, { onName: (name) => names.push(name), onWhole: () => { whole += 1 } })
      const until = async (what: string, isTrue: () => boolean): Promise<void> => {
        for (let turn = 0; turn < 200 && !isTrue(); turn += 1) await new Promise((resolve) => setTimeout(resolve, 10))
        assert.ok(isTrue(), what)
      }
      watch.refresh()
      try {
        writeFileSync(join(folder, 'a.json'), '1')
        await until('a file', () => names.includes('a.json'))
        rmSync(folder, { recursive: true })
        await until('the removal', () => whole > 0)
        const before = whole
        mkdirSync(folder)
        await until('the new folder', () => whole > before)
        names.length = 0
        writeFileSync(join(folder, 'b.json'), '1')
        await until('a file in the new folder', () => names.includes('b.json'))
      } finally {
        watch.close()
      }
    }],
    ['turning sessions off or on in a terminal is told once each, also when the settings folder is new', async () => {
      const file = join(new Lab(account).root, 'settings/cfab/sessions.off')
      let told = 0
      const watch = new SwitchWatch(file, systemWatch, systemClock, () => { told += 1 })
      const until = async (count: number): Promise<void> => {
        for (let turn = 0; turn < 200 && told < count; turn += 1) await new Promise((resolve) => setTimeout(resolve, 10))
        await new Promise((resolve) => setTimeout(resolve, 50))
        assert.equal(told, count)
      }
      watch.start()
      try {
        mkdirSync(dirname(file), { recursive: true })
        writeFileSync(file, '')
        await until(1)
        writeFileSync(join(dirname(file), 'local.json'), '{}')
        rmSync(file)
        await until(2)
        writeFileSync(file, '')
        await until(3)
      } finally {
        watch.stop()
      }
    }],
    ['a folder that cannot be watched is read every few seconds until a watch holds', async () => {
      const lab = new Lab(account)
      const said: unknown[][] = []
      const warn = console.warn
      const { start } = lab.watch
      let isFull = true
      const watch: StartWatch = (folder, onEvent, onError) => {
        if (isFull) throw Object.assign(new Error('full'), { code: 'ENOSPC' })
        return start(folder, onEvent, onError)
      }
      const store = new RecordStore({
        records: lab.records, uid: process.getuid?.() ?? 0, processes: lab.processes, clock: lab.clock, watch, onChanged: () => {}, onGone: () => {}
      })
      console.warn = (...words) => void said.push(words)
      try {
        store.start()
        lab.put(ONE, lab.live())
        await lab.clock.advance(5 * SECOND)
        assert.deepEqual(store.all().map(({ record }) => record.id), [ONE])
        await lab.clock.advance(20 * SECOND)
        assert.deepEqual([said.length, String(said[0]).includes('ENOSPC')], [1, true])
        isFull = false
        await lab.clock.advance(5 * SECOND)
        assert.deepEqual(lab.watch.watched(), [lab.records])
        lab.put(TWO, lab.live())
        lab.watch.tell(lab.path(TWO))
        assert.equal(store.all().length, 2)
      } finally {
        console.warn = warn
        store.stop()
      }
      isFull = true
      const waiting = lab.clock.pending()
      const names = new FolderWatch(lab.records, watch, lab.clock, { onName: () => {}, onWhole: () => {} })
      console.warn = () => {}
      names.refresh()
      console.warn = warn
      names.close()
      assert.equal(lab.clock.pending(), waiting)
    }],
    ['a list that cannot be made sends nothing and keeps the app running', async () => {
      let broken = false
      const lab = new Lab(account, { store: async () => { if (broken) throw new Error('no settings'); return '/h/.cfab' } })
      await lab.begin()
      broken = true
      lab.write(ONE, lab.live())
      await lab.clock.advance(SECOND)
      assert.equal(lab.sentAt.length, 0)
    }]
  ]
}
