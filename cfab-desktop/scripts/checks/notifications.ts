import assert from 'node:assert/strict'
import { rmSync } from 'node:fs'
import { NotificationService, type SystemNotification } from '../../src/main/notifications/NotificationService'
import { SessionStateDetector } from '../../src/main/sessions/stateDetect'
import type { Attendance } from '../../src/shared/bots/alerts'
import { alertWords } from '../../src/shared/bots/botText'
import { DEFAULT_SETTINGS, type NotificationNavigatePayload, type NotificationPolicyMode, type SessionInfo, type SessionState, type Settings } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { HandClock, Lab, settled, type LabOptions } from './doubles'
import { a_link, aBot, SECOND, SID, stamp, T0 } from './fixtures'
import type { Definition } from './runner'
import { putFile, STOCK_ALERTS, withStarts, type StartLab } from './startLab'

const OTHER = '1111111111111111'

class MadeUpNotification implements SystemNotification {
  readonly title: string
  readonly body: string
  isShown = false
  isClosed = false
  private readonly listeners = new Map<string, () => void>()

  constructor({ title, body }: { title: string; body: string }) {
    this.title = title
    this.body = body
  }

  on(event: string, listener: () => void): void { this.listeners.set(event, listener) }
  show(): void { this.isShown = true }
  close(): void { this.isClosed = true }
  click(): void { this.listeners.get('click')?.() }
}

/** The service with everything around it made up. */
export class Notices {
  readonly shown: MadeUpNotification[] = []
  readonly cleared: string[] = []
  readonly asked: NotificationNavigatePayload[] = []
  walls = 0
  readonly service: NotificationService

  constructor(
    bots: () => Promise<readonly SessionInfo[]>,
    mode: NotificationPolicyMode = 'waitingOnly',
    settings?: () => Promise<Settings>,
    { attendance = () => ({ isAt: false, last: null }), clock = new HandClock() }: { attendance?: (id: string) => Attendance; clock?: HandClock } = {}
  ) {
    const windowManager = {
      focusWorkbenchAndNavigate: async (payload: NotificationNavigatePayload) => void this.asked.push(payload),
      openCommandCenter: async () => void (this.walls += 1)
    }
    this.service = new NotificationService({
      getSettings: settings ?? (async () => ({ ...DEFAULT_SETTINGS, notificationPolicy: { mode } })),
      windowManager,
      bots,
      attendance,
      clock,
      make: (words) => {
        const made = new MadeUpNotification(words)
        this.shown.push(made)
        return made
      }
    })
    this.service.onRecordCleared((id) => this.cleared.push(id))
  }

  get titles(): string[] {
    return this.shown.map(({ title }) => title)
  }
}

export const WORKING = { state: 'working', kind: null, report: 'busy', source: 'agent', since: stamp(T0) }
export const waits = (kind: string, since = T0): Record<string, unknown> => ({ state: 'waiting', kind, report: 'blocked', source: 'agent', since: stamp(since) })
const LIMITS = { name: 'factory: session-limits', type: 'factory', link: a_link({ feature: 'session-limits', title: 'Session limits' }) }

interface NoticeLab { lab: Lab; notices: Notices; say: (id: string, over: Record<string, unknown>) => Promise<void> }

/** An app that is running, told of its bots as the real one is. */
export async function aNoticeLab(account: ThrowawayAccount, prepare: (lab: Lab) => void = () => {}, mode?: NotificationPolicyMode, settings?: () => Promise<Settings>, options: LabOptions = {}): Promise<NoticeLab> {
  const known = new Map<string, Record<string, unknown>>()
  const clock = new HandClock(T0 + 60 * SECOND)
  const attendance = (id: string): Attendance => lab.directory.attendance(id)
  const notices: Notices = new Notices(() => lab.directory.list(), mode, settings, { attendance, clock })
  const lab: Lab = new Lab(account, { ...options, clock, onChanged: () => void notices.service.botsChanged() })
  prepare(lab)
  await lab.begin()
  await settled()
  let revision = 1
  const say = async (id: string, over: Record<string, unknown>): Promise<void> => {
    const record = { ...(known.get(id) ?? lab.live()), ...over, revision: (revision += 1) }
    known.set(id, record)
    lab.write(id, record)
    await lab.clock.advance(SECOND)
    await settled()
  }
  return { lab, notices, say }
}

async function aNotifiedWait(account: ThrowawayAccount): Promise<NoticeLab> {
  const made = await aNoticeLab(account)
  await made.say(SID, { ...LIMITS, status: WORKING })
  await made.say(SID, { status: waits('permission', T0 + SECOND) })
  assert.equal(made.notices.shown.length, 1)
  return made
}

export const until = async (isSo: () => boolean): Promise<void> => {
  for (let turn = 0; turn < 200 && !isSo(); turn += 1) await new Promise((resolve) => setTimeout(resolve, 10))
}

/** An agent of the app that asks something, by the guess about its screen. */
async function aGuessedWait(account: ThrowawayAccount, check: (start: StartLab, notices: Notices) => Promise<void>): Promise<void> {
  const notices: Notices = new Notices(() => lab?.directory.list() ?? Promise.resolve([]))
  let lab: Lab | undefined
  const options = {
    prepare: (_: unknown, root: string) => putFile(`${root}/c/cfab/sessions.off`),
    settings: { waitingDetectionThresholds: { ...DEFAULT_SETTINGS.waitingDetectionThresholds, idleMs: 5 } },
    lab: { onChanged: () => void notices.service.botsChanged() }
  }
  await withStarts(account, options, async (start) => {
    lab = start.lab
    await notices.service.botsChanged()
    start.nextPid = 700
    await start.start({ attachment: STOCK_ALERTS })
    start.terminal.say('Proceed? (y/n)')
    await until(() => start.told.some(([, state]) => state === 'waiting-for-input'))
    await start.lab.clock.advance(SECOND)
    await settled()
    await check(start, notices)
  })
}

/** What the app guesses once the output has stopped, and the words it found. */
async function guessOf(agentType: SessionInfo['agentType'], ...output: string[]): Promise<[SessionState, string | undefined]> {
  let guess: [SessionState, string | undefined] = ['running', undefined]
  const detector = new SessionStateDetector({
    isShell: agentType === 'shell',
    getThresholds: async () => ({ ...DEFAULT_SETTINGS.waitingDetectionThresholds, idleMs: 0 }),
    onTransition: (state, meta) => { guess = [state, meta?.promptExcerpt] },
    pollIntervalMs: 60_000
  })
  for (const part of output) detector.recordChunk(Buffer.from(part))
  await settled()
  detector.stop()
  return guess
}

export function notificationChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R14-T1] a bot that begins to wait raises one notification with its name, its work and its question\'s kind', async () => {
      const { notices } = await aNotifiedWait(account)
      assert.deepEqual(notices.shown.map(({ title, body, isShown }) => [title, body, isShown]),
        [['Factory: Session limits needs your permission', 'Store Ops', true]])
    }],
    ['[R14-T2] each kind has its own words', () => {
      const [question, auth] = (['question', 'auth'] as const).map((need) => alertWords(aBot({ look: 'waiting', need, job: 'factory' }), need).title)
      assert.ok(question.endsWith(' has a question') && auth.endsWith(' asks you to sign in'), `${question} ${auth}`)
    }],
    ['[R14-T3] the same wait raises nothing twice', async () => {
      const { notices, say } = await aNotifiedWait(account)
      for (let turn = 0; turn < 3; turn += 1) await say(SID, {})
      await say(SID, { windows: { open: 2 } })
      assert.equal(notices.shown.length, 1)
    }],
    ['[R14-T4] another question right after the first is a new wait', async () => {
      const { notices, say } = await aNotifiedWait(account)
      await say(SID, { status: waits('question', T0 + 6 * SECOND) })
      assert.deepEqual(notices.shown.map(({ isClosed }) => isClosed), [true, false])
      const planner = await aNoticeLab(account)
      await planner.say(SID, { status: WORKING })
      await planner.say(SID, { status: waits('permission', T0 + SECOND) })
      await planner.say(SID, { status: waits('question', T0 + 6 * SECOND) })
      assert.deepEqual(planner.notices.shown.map(({ isClosed }) => isClosed), [true])
    }],
    ['[R14-T5] a bot that already waits when the app starts raises nothing', async () => {
      const { lab, notices } = await aNoticeLab(account, (lab) => lab.put(SID, { ...lab.live(), status: waits('permission') }))
      await lab.clock.advance(10 * SECOND)
      assert.equal((await lab.directory.list())[0].need, 'permission')
      assert.deepEqual(notices.titles, [])
    }],
    ['[R14-T6] a bot that waits again after the start is notified', async () => {
      const { notices, say } = await aNoticeLab(account, (lab) => lab.put(SID, { ...lab.live(), status: waits('permission') }))
      await say(SID, { status: { ...WORKING, since: stamp(T0 + SECOND) } })
      await say(SID, { status: waits('permission', T0 + 2 * SECOND) })
      assert.equal(notices.shown.length, 1)
    }],
    ['[R14-T7] an answer anywhere clears the notification', async () => {
      const { notices, say } = await aNotifiedWait(account)
      const [entry] = notices.service.list()
      assert.equal(entry.seen, false)
      await say(SID, { status: { ...WORKING, since: stamp(T0 + 5 * SECOND) } })
      assert.equal(notices.shown[0].isClosed, true)
      assert.deepEqual(notices.cleared, [entry.id])
      assert.equal(notices.service.list()[0].seen, true)
    }],
    ['[R14-T8] the end of a bot that waits clears its notification', async () => {
      const { lab, notices, say } = await aNotifiedWait(account)
      await say(OTHER, { status: waits('auth', T0 + SECOND) })
      assert.equal(notices.shown.length, 2)
      await say(SID, { ended: { at: stamp(T0 + 9 * SECOND), how: 'ended', cause: 'exit', exit_code: 0, signal: null } })
      rmSync(lab.path(OTHER))
      lab.watch.tell(lab.path(OTHER))
      await lab.clock.advance(SECOND)
      await settled()
      assert.deepEqual(notices.shown.map(({ isClosed }) => isClosed), [true, true])
    }],
    ['[R14-T9] an entry that is cleared before it was seen lowers the number at the bell', async () => {
      const { notices, say } = await aNotifiedWait(account)
      await say(OTHER, { status: waits('auth', T0 + SECOND) })
      const numbers = [notices.service.getUnseenCount()]
      const later = { status: { ...WORKING, since: stamp(T0 + 5 * SECOND) } }
      await say(SID, later)
      numbers.push(notices.service.getUnseenCount())
      notices.service.markSeen()
      numbers.push(notices.service.getUnseenCount())
      await say(OTHER, later)
      numbers.push(notices.service.getUnseenCount())
      assert.deepEqual(numbers, [2, 1, 0, 0])
    }],
    ['[R14-T10] a planner that stopped is told, one that only went quiet is not', async () => {
      const { lab, notices, say } = await aNoticeLab(account)
      await say(SID, { status: WORKING })
      await say(OTHER, { status: { ...WORKING, source: 'screen' } })
      const idle = { state: 'idle', kind: null, report: 'idle', since: stamp(T0 + 40 * SECOND) }
      await lab.clock.advance(40 * SECOND)
      await say(SID, { status: { ...idle, source: 'agent' } })
      await say(OTHER, { status: { ...idle, source: 'screen' } })
      await lab.clock.advance(20 * SECOND)
      assert.deepEqual((await lab.directory.list()).map(({ need }) => need).sort(), ['quiet', 'stopped-turn'])
      assert.deepEqual(notices.titles, ['Planner: Stock Alerts is waiting for you'])
    }],
    ['[R14-T11] with notifications turned off a wait raises nothing and has nothing to clear', async () => {
      const { notices, say } = await aNoticeLab(account, undefined, 'none')
      await say(SID, { status: WORKING })
      await say(SID, { status: waits('permission', T0 + SECOND) })
      await say(SID, { status: { ...WORKING, since: stamp(T0 + 5 * SECOND) } })
      assert.deepEqual([notices.titles, notices.cleared, notices.service.list()], [[], [], []])
    }],
    ['[R14-T12] a bot the app holds is notified from the app\'s guess, with the words it found', () => aGuessedWait(account, async (_, notices) => {
      assert.deepEqual(notices.shown.map(({ body }) => body), ['Proceed? (y/n)'])
    })],
    ['a shell of the app that waits for an answer is notified once, with its own words', async () => {
      const shell = aBot({ id: 'shell-1', name: 'storefront', agentType: 'shell', job: null, hold: 'app', state: 'running', look: 'working' })
      let now: SessionInfo = shell
      const notices = new Notices(async () => [now])
      await notices.service.botsChanged()
      now = { ...shell, state: 'waiting-for-input', since: T0 + SECOND, look: 'waiting', guessedWords: 'Overwrite? (y/n)' }
      await notices.service.botsChanged()
      await notices.service.botsChanged()
      assert.deepEqual(notices.shown.map(({ title, body }) => [title, body]), [['storefront needs you', 'Overwrite? (y/n)']])
      now = shell
      await notices.service.botsChanged()
      assert.equal(notices.cleared.length, 1)
      assert.equal(alertWords({ ...shell, guessedWords: undefined }, 'shell').body, 'It waits for input.')
    }],
    ['a prompt that sets the title of the terminal does not make a shell wait', async () => {
      const title = '\x1b]0;me@host: ~\x07'
      const prompt = `\x1b[?2004h${title}\x1b[01;32mme@host\x1b[00m:\x1b[01;34m~\x1b[00m$ `
      assert.deepEqual(await guessOf('shell', prompt), ['idle', undefined])
      for (let cut = 1; cut < prompt.length; cut += 1) {
        assert.deepEqual(await guessOf('shell', prompt.slice(0, cut), prompt.slice(cut)), ['idle', undefined], `cut at ${cut}`)
      }
      assert.deepEqual(await guessOf('shell', `\x1b]52;c;${'QUJD'.repeat(400)}`, 'QUJD\x07', '\x1b]9;4;1;50\x07~$ '), ['idle', undefined])
    }],
    ['a shell waits after a bell, a message or a question, and its words have no control sequences', async () => {
      const title = '\x1b]0;me@host: ~\x07'
      assert.deepEqual(await guessOf('shell', `${title}done\x07`), ['waiting-for-input', 'done'])
      assert.deepEqual(await guessOf('shell', 'build\n\x1b]9;Approval', ' requested\x07'), ['waiting-for-input', 'build'])
      assert.deepEqual(await guessOf('shell', `${title}\x1b[?25h\x1b[1mOverwrite? (y/n)\x1b[0m\x1b[?25h `), ['waiting-for-input', 'Overwrite? (y/n)'])
    }],
    ['an agent of the app that sets its title and is silent still waits', async () => {
      assert.equal((await guessOf('planner', '\x1b]0;Approve?\x07'))[0], 'waiting-for-input')
    }],
    ['[R14-T13] one bot is never notified from two sources', () => aGuessedWait(account, async (start, notices) => {
      const pid = start.terminal.pid
      start.lab.write(SID, {
        connection: 'not_connected', helper: null, agent: { name: 'claude', pid, start: pid, boot: 'boot-a' },
        status: { state: 'unknown', kind: null, source: 'none', since: stamp(T0) }
      })
      await start.lab.clock.advance(SECOND)
      await settled()
      assert.equal((await start.lab.directory.list()).length, 1)
      assert.equal(notices.shown.length, 1)
    })],
    ['[R14-T14] a notification for a held bot never has the words of its question', async () => {
      const { title, body } = alertWords(aBot({
        look: 'waiting', need: 'permission', guessedWords: 'Run rm -rf build?',
        link: { kind: 'feature', epic: 'store-ops', feature: 'stock-alerts', title: 'Stock Alerts', epicTitle: 'Store Ops', here: true, inBranch: true }
      }), 'permission')
      const { notices } = await aNotifiedWait(account)
      assert.ok(title && body)
      assert.ok(!`${title} ${body} ${JSON.stringify([notices.shown, notices.service.list()])}`.includes('rm -rf'))
    }],
    ['[R14-T15] a click leads to the bot', async () => {
      const { notices } = await aNotifiedWait(account)
      notices.shown[0].click()
      assert.deepEqual([notices.asked, notices.walls], [[{ sessionRef: SID }], 0])
    }],
    ['[R14-T16] settings that cannot be read do not break the watching', async () => {
      const unhandled: unknown[] = []
      const note = (reason: unknown): void => void unhandled.push(reason)
      process.on('unhandledRejection', note)
      let reads = 0
      const settings = async (): Promise<Settings> => {
        if ((reads += 1) === 1) throw new Error('cannot be read')
        return DEFAULT_SETTINGS
      }
      try {
        const { notices, say } = await aNoticeLab(account, undefined, undefined, settings)
        await say(SID, { ...LIMITS, status: waits('permission', T0 + SECOND) })
        await say(OTHER, { name: 'Cart bot', type: null, link: null, status: waits('permission', T0 + SECOND) })
        assert.ok(notices.titles.includes('Cart bot needs your permission'))
        assert.deepEqual(unhandled, [])
      } finally {
        process.off('unhandledRejection', note)
      }
    }],
    ['[R14-T17] runs are notified as before', async () => {
      const { service, titles, shown } = new Notices(async () => [], 'all')
      assert.deepEqual(titles, [])
      for (let turn = 0; turn < 2; turn += 1) await service.notifyRunPaused('r1', { paused_at: stamp(T0) })
      for (let turn = 0; turn < 2; turn += 1) await service.notifyRunTerminal('r1', 'completed')
      assert.deepEqual(shown.map(({ title }) => title), ['The run for r1 is paused and waits for you', 'The run for r1 finished'])
    }]
  ]
}
