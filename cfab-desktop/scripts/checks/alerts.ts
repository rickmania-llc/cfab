import assert from 'node:assert/strict'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { SettingsStore } from '../../src/main/SettingsStore'
import type { Attendance } from '../../src/shared/bots/alerts'
import { alertWords } from '../../src/shared/bots/botText'
import { DEFAULT_SETTINGS, type BotNeed, type BotRequest, type NotificationPolicyMode, type SessionInfo, type Settings } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { appSessions, HandClock, Lab, settled } from './doubles'
import { a_link, aBot, aBotsRun, DESKTOP_ROOT, HOUR, MINUTE, SECOND, SID, stamp, STORE, T0 } from './fixtures'
import { HandWindow } from './madeUpHelper'
import { aNoticeLab, Notices, waits, WORKING } from './notifications'
import { aPermission, FollowLab, lastFollowing, live, newHelper } from './requests'
import type { Definition } from './runner'
import { openView } from './viewLab'

const OTHER = '1111111111111111'
const SECRET = 'zebra-4711'
const LINK = { kind: 'feature', epic: 'store-ops', feature: 'stock-alerts', title: 'Stock alerts', here: true, inBranch: true } as SessionInfo['link']
const FACTORY = { job: 'factory', agentType: 'factory' } as const

const asks = (id: string, kind: BotRequest['kind'] = 'question', over: Partial<BotRequest> = {}): BotRequest => ({
  id, kind, text: SECRET, about: null, ofHelper: false, since: T0 + HOUR, canAnswer: true, why: null, questions: [], ...over
})

const ended = (at: number): Partial<SessionInfo> => ({
  look: 'stopped', need: 'stopped-unexpectedly', state: 'exited', since: at,
  ended: { at, how: 'unexpected', cause: 'helper_gone', exitCode: null, signal: null }
})

/** The service over bots that a check moves by hand. */
class AlertLab {
  readonly clock = new HandClock(T0)
  readonly notices: Notices
  private readonly bots = new Map<string, SessionInfo>()
  private readonly present = new Map<string, Attendance>()

  constructor(mode: NotificationPolicyMode = 'all', settings?: () => Promise<Settings>) {
    this.notices = new Notices(async () => [...this.bots.values()], mode, settings, {
      clock: this.clock,
      attendance: (id) => this.present.get(id) ?? { isAt: false, last: null }
    })
  }

  async begin(...bots: SessionInfo[]): Promise<this> {
    for (const bot of bots) this.bots.set(bot.id, bot)
    await this.notices.service.botsChanged()
    return this
  }

  /** Each change is a second after the one before, and so is its wait. */
  async say(over: Partial<SessionInfo>, id = SID): Promise<void> {
    await this.clock.advance(SECOND)
    const bot = this.bots.get(id)
    assert.ok(bot)
    this.bots.set(id, { ...bot, since: this.clock.now(), ...over })
    await this.notices.service.botsChanged()
  }

  works(id = SID): Promise<void> {
    return this.say({ look: 'working', state: 'running', need: null, requests: [] }, id)
  }

  needs(need: BotNeed, over: Partial<SessionInfo> = {}, id = SID): Promise<void> {
    return this.say({ look: 'waiting', state: 'waiting-for-input', need, ...over }, id)
  }

  comes(id = SID): void {
    this.present.set(id, { isAt: true, last: this.clock.now() })
  }

  leaves(id = SID): void {
    this.present.set(id, { isAt: false, last: this.clock.now() })
  }

  get titles(): string[] {
    return this.notices.titles
  }
}

const working = (over: Partial<SessionInfo> = {}): SessionInfo => aBot({ id: SID, link: LINK, look: 'working', state: 'running', ...over })
const aLab = (over: Partial<SessionInfo> = {}, mode?: NotificationPolicyMode): Promise<AlertLab> => new AlertLab(mode).begin(working(over))
const three = (): SessionInfo[] => ['a', 'b', 'c'].map((id) => working({ id }))

export function alertChecks(account: ThrowawayAccount): Definition[] {
  let stores = 0
  /** A settings file, which *text* is the content of. */
  const aStore = (text?: string): { open: () => SettingsStore; file: () => Record<string, unknown> } => {
    const path = join(account.root, `alerts-${(stores += 1)}`, 'settings.json')
    mkdirSync(join(path, '..'), { recursive: true })
    if (text !== undefined) writeFileSync(path, text)
    return { open: () => new SettingsStore(path), file: () => JSON.parse(readFileSync(path, 'utf8')) as Record<string, unknown> }
  }
  const old = (mode: unknown, over: Record<string, unknown> = {}): string => {
    const settings = { ...DEFAULT_SETTINGS, notificationDefaults: undefined, notificationNotice: undefined }
    return JSON.stringify({ ...settings, notificationPolicy: { mode }, ...over })
  }
  const modeOf = async (store: SettingsStore): Promise<[NotificationPolicyMode, boolean]> => {
    const { notificationPolicy, notificationNotice } = await store.get()
    return [notificationPolicy.mode, notificationNotice]
  }

  return [
    ['[R8-T1] a planner that begins to wait alerts once', async () => {
      for (const need of ['question', 'auth', 'stopped-turn'] as const) {
        const lab = await aLab()
        await lab.needs(need)
        assert.deepEqual(lab.titles, ['Planner: Stock alerts is waiting for you', 'Planner: Stock alerts asks you to sign in'].slice(need === 'auth' ? 1 : 0).slice(0, 1))
      }
    }],
    ['[R8-T2] three questions while the user is there raise nothing', async () => {
      const lab = await aLab()
      lab.comes()
      for (let turn = 0; turn < 3; turn += 1) {
        await lab.needs('question')
        await lab.works()
      }
      assert.deepEqual(lab.titles, [])
    }],
    ['[R8-T3] after the user has left the next question alerts, and one more does not', async () => {
      const lab = await aLab()
      lab.comes()
      await lab.needs('question')
      await lab.works()
      lab.leaves()
      await lab.needs('question')
      await lab.works()
      await lab.needs('question')
      await lab.works()
      await lab.needs('stopped-turn')
      assert.equal(lab.titles.length, 1)
    }],
    ['[R8-T4] after the user was there again the next question alerts again', async () => {
      const lab = await aLab()
      await lab.needs('question')
      await lab.works()
      lab.comes()
      await lab.works()
      lab.leaves()
      await lab.needs('question')
      assert.equal(lab.titles.length, 2)
    }],
    ['[R8-T4] a visit in a terminal and one in the app are both noticed', async () => {
      const lab = await new FollowLab(account).bots({ [SID]: {} })
      const { directory, clock } = lab.lab
      assert.deepEqual(directory.attendance(SID), { isAt: false, last: null, isUnsure: true })
      await lab.live({ at: true }, SID)
      await lab.live({ at: false }, SID)
      const { isAt, last } = directory.attendance(SID)
      assert.ok(!isAt && last !== null && last >= clock.now() - 2 * SECOND, String(last))
      await clock.advance(MINUTE)
      const window = new HandWindow()
      directory.windowFocused(window.contents)
      await openView(lab.lab, { id: SID, window })
      assert.equal(directory.attendance(SID).isAt, true)
      await clock.advance(MINUTE)
      directory.windowBlurred()
      assert.deepEqual(directory.attendance(SID), { isAt: false, last: clock.now() })
    }],
    ['[R8-T4] what a bot asks right after its start waits until its helper says whether the user is there', async () => {
      const titles = async (at: boolean | null): Promise<number[]> => {
        const { lab, notices } = await aNoticeLab(account, undefined, 'all', undefined, { follows: true })
        const helper = lab.bot(SID, { type: 'planner', status: waits('question') }, newHelper())
        lab.store.readAll()
        await lab.clock.advance(SECOND)
        await settled()
        const before = notices.titles.length
        if (at !== null) lastFollowing(helper).tell('live', live({ status: waits('question'), at }))
        await lab.clock.advance(5 * SECOND)
        await settled()
        return [before, notices.titles.length]
      }
      assert.deepEqual([await titles(true), await titles(false), await titles(null)], [[0, 0], [0, 1], [0, 1]])
    }],
    ['[R8-T4] an answer from the app counts as a visit', async () => {
      const lab = await new FollowLab(account).bots({ [SID]: {} })
      await lab.live({ requests: [aPermission()] }, SID)
      const answered = lab.lab.directory.answer(SID, 'p-1', { allow: true })
      lab.side(SID).tell('answered', { id: 'p-1', is_sent: true, why: null })
      await answered
      assert.equal(lab.lab.directory.attendance(SID).last, lab.lab.clock.now())
    }],
    ['[R8-T5] leaving without an answer raises nothing', async () => {
      const lab = await aLab()
      lab.comes()
      await lab.needs('question')
      const since = lab.clock.now()
      lab.leaves()
      await lab.say({ since })
      await lab.say({ since, lastActivity: 'x' })
      assert.deepEqual(lab.titles, [])
    }],
    ['[R8-T6] a bot that works alone alerts for each new request', async () => {
      const lab = await aLab(FACTORY)
      const since = T0 + 5 * SECOND
      await lab.needs('question', { since, requests: [asks('A')] })
      await lab.needs('question', { since, requests: [asks('B')] })
      await lab.works()
      assert.equal(lab.titles.length, 2)
    }],
    ['[R8-T7] the same request alerts once', async () => {
      const lab = await aLab(FACTORY)
      for (let turn = 0; turn < 10; turn += 1) await lab.needs('question', { requests: [asks('A')], lastActivity: `x${turn}` })
      assert.equal(lab.titles.length, 1)
    }],
    ['[R8-T7] a request whose helper is away for a moment, or that is told late, alerts once', async () => {
      for (const steps of [[[asks('A')], [], [asks('A')]], [[], [asks('A')], [], [asks('A')]]]) {
        const lab = await aLab(FACTORY)
        for (const requests of steps) await lab.needs('question', { since: T0 + SECOND, requests })
        assert.equal(lab.titles.length, 1)
      }
    }],
    ['[R8-T8] each need of a run and a sign-in alerts for a bot that works alone', async () => {
      const words: [BotNeed, Partial<SessionInfo>, string][] = [
        ['auth', {}, 'Factory: Stock alerts asks you to sign in'],
        ['run-paused', { run: aBotsRun({ paused: true, pausedAt: stamp(T0) }) }, 'Factory: Stock alerts is paused and waits for you'],
        ['run-stopped', { run: aBotsRun() }, 'Factory: Stock alerts stopped before its run was finished'],
        ['run-failed', { run: aBotsRun({ status: 'failed' }) }, 'The run for Stock alerts failed']
      ]
      for (const [need, over, title] of words) {
        const lab = await aLab(FACTORY)
        await lab.needs(need, over)
        await lab.clock.advance(5 * SECOND)
        assert.deepEqual(lab.titles, [title])
      }
      const index = await aLab({ job: 'index', agentType: 'index' })
      await index.needs('run-failed', { index: { mapped: 0, total: null, reason: 'The run was given up.' } })
      assert.deepEqual(index.titles, ['The index of Stock alerts failed'])
    }],
    ['[R8-T8] a pause that goes on alerts once, whatever is said to its bot, and the next pause again', async () => {
      const lab = await aLab(FACTORY)
      for (const pausedAt of [stamp(T0), stamp(T0), stamp(T0 + HOUR)]) {
        const run = aBotsRun({ paused: true, pausedAt })
        await lab.needs('run-paused', { run })
        await lab.notices.service.notifyRunPaused('r1', { paused_at: pausedAt })
        await lab.works()
      }
      assert.equal(lab.titles.length, 2)
    }],
    ['[R8-T9] nothing is raised for a bot that works alone while the user is at it', async () => {
      const lab = await aLab(FACTORY)
      lab.comes()
      await lab.needs('question', { requests: [asks('A')] })
      await lab.needs('run-paused', { requests: [], run: aBotsRun({ paused: true, pausedAt: stamp(T0) }) })
      await lab.say({ look: 'resting', need: null, run: aBotsRun({ status: 'completed' }) })
      await lab.notices.service.notifyRunTerminal('r1', 'completed')
      lab.leaves()
      await lab.notices.service.notifyRunTerminal('r1', 'completed')
      await lab.say({ lastActivity: 'x' })
      assert.deepEqual(lab.titles, [])
    }],
    ['[R8-T10] a permission alerts for every job', async () => {
      for (const job of ['planner', 'review', 'factory', 'knowledge', null] as const) {
        const lab = await aLab({ job })
        await lab.needs('permission', { requests: [asks('p-1', 'permission')] })
        await lab.works()
        await lab.needs('permission', { requests: [asks('p-2', 'permission')] })
        assert.equal(lab.titles.length, 2, String(job))
        lab.comes()
        await lab.needs('permission', { requests: [asks('p-3', 'permission')] })
        assert.equal(lab.titles.length, 2, String(job))
      }
    }],
    ['[R8-T11] with an older helper each new wait for permission alerts', async () => {
      const { notices, say } = await aNoticeLab(account)
      await say(SID, { status: WORKING })
      await say(SID, { status: waits('permission', T0 + MINUTE) })
      await say(SID, { windows: { open: 2 } })
      await say(SID, { status: waits('permission', T0 + 6 * MINUTE) })
      assert.equal(notices.shown.length, 2)
    }],
    ['[R8-T12] a finished run raises one alert, not two', async () => {
      const done = { look: 'resting', need: null, run: aBotsRun({ status: 'completed' }) } as const
      const orders: ((lab: AlertLab) => Promise<void>)[] = [
        async (lab) => { await lab.say(done); await lab.notices.service.notifyRunTerminal('r1', 'completed', 'stock-alerts') },
        async (lab) => { await lab.notices.service.notifyRunTerminal('r1', 'completed', 'stock-alerts'); await lab.say(done) },
        async (lab) => { await lab.needs('run-stopped'); await lab.say(done) },
        async (lab) => { await Promise.all([lab.say(done), lab.notices.service.notifyRunTerminal('r1', 'completed')]) }
      ]
      for (const order of orders) {
        const lab = await aLab({ ...FACTORY, run: aBotsRun() })
        await order(lab)
        await lab.clock.advance(10 * SECOND)
        assert.equal(lab.titles.length, 1, lab.titles.join())
        assert.match(lab.titles[0], /^The run for .* finished$/)
      }
    }],
    ['[R8-T12] a failed run raises one alert, not two', async () => {
      const lab = await aLab({ ...FACTORY, run: aBotsRun() })
      await lab.notices.service.notifyRunTerminal('r1', 'failed', 'stock-alerts')
      await lab.needs('run-failed', { run: aBotsRun({ status: 'failed' }) })
      await lab.notices.service.notifyRunTerminal('r1', 'failed', 'stock-alerts')
      assert.deepEqual(lab.titles, ['The run for Stock alerts failed'])
      const without = await new AlertLab().begin()
      await without.notices.service.notifyRunTerminal('r1', 'failed', 'stock-alerts')
      assert.deepEqual(without.titles, ['The run for stock-alerts failed'])
    }],
    ['[R8-T13] a finished index and a finished change of the knowledge alert', async () => {
      let indexedAt: number | null = T0 - HOUR
      const ids = { index: SID, knowledge: '1111111111111111', idle: '2222222222222222' }
      const { lab, notices, say } = await aNoticeLab(account, () => {}, 'all', undefined, { indexedAt: async () => indexedAt })
      const link = a_link({ kind: 'project', epic: null, feature: null, project: 'storefront', title: null })
      for (const [name, id] of Object.entries(ids)) await say(id, { type: name === 'index' ? 'index' : 'knowledge', link, status: WORKING, started_at: stamp(T0) })
      await say(ids.knowledge, { link: { ...link, did: ['system add'] } })
      const idle = { ...WORKING, state: 'idle', report: 'idle', since: stamp(T0 + 40 * SECOND) }
      for (const id of Object.values(ids)) await say(id, { status: idle })
      assert.deepEqual(notices.titles, ['Knowledge: storefront has finished'])
      indexedAt = T0 + MINUTE
      lab.directory.knowledgeChanged('storefront')
      await lab.clock.advance(SECOND)
      await settled()
      assert.deepEqual(notices.titles, ['Knowledge: storefront has finished', 'The index of storefront is finished'])
    }],
    ['[R8-T14] bots that stop unexpectedly together raise one alert', async () => {
      const lab = await new AlertLab().begin(...three())
      for (const id of ['a', 'b', 'c']) await lab.say(ended(lab.clock.now()), id)
      assert.deepEqual(lab.titles, [])
      await lab.clock.advance(SECOND)
      assert.deepEqual(lab.titles, ['3 bots stopped unexpectedly'])
    }],
    ['[R8-T15] a shared card is alerted only once', async () => {
      const lab = await new AlertLab().begin(...three())
      for (const id of ['a', 'b', 'c']) await lab.say(ended(T0), id)
      await lab.clock.advance(5 * SECOND)
      await lab.clock.advance(HOUR)
      await lab.say({ ...ended(T0), lastActivity: 'x' }, 'a')
      await lab.clock.advance(5 * SECOND)
      assert.equal(lab.titles.length, 1)
    }],
    ['[R8-T16] a stop that comes after the alert was raised is told alone', async () => {
      const lab = await new AlertLab().begin(...three())
      await lab.say(ended(T0), 'a')
      await lab.clock.advance(3 * SECOND)
      const title = 'Planner: Stock alerts stopped unexpectedly'
      assert.deepEqual(lab.titles, [title])
      await lab.say(ended(T0 + 4 * SECOND), 'b')
      await lab.clock.advance(5 * SECOND)
      assert.deepEqual(lab.titles, [title, title])
      assert.deepEqual(lab.notices.service.list().map(({ sessionRef }) => sessionRef), ['b', 'a'])
    }],
    ['[R8-T17] a stop that was dismissed before its alert raises nothing', async () => {
      const lab = await aLab()
      await lab.say(ended(T0))
      await lab.say({ look: 'ended', need: null })
      await lab.clock.advance(5 * SECOND)
      assert.deepEqual(lab.titles, [])
    }],
    ['[R8-T18] a bot that only went quiet raises nothing', async () => {
      for (const job of ['planner', 'factory'] as const) {
        const lab = await aLab({ job })
        await lab.needs('quiet')
        assert.deepEqual(lab.titles, [])
      }
    }],
    ['[R8-T19] what waits when the app starts raises nothing', async () => {
      const lab = await new AlertLab().begin(
        working({ ...FACTORY, look: 'waiting', need: 'question', requests: [asks('A')] }),
        working({ ...FACTORY, id: 'b', look: 'waiting', need: 'run-paused', run: aBotsRun({ paused: true, pausedAt: stamp(T0) }) }),
        working({ id: 'c', look: 'waiting', need: 'permission', requests: [asks('p-1', 'permission')] }),
        working({ ...FACTORY, id: 'd', look: 'resting', run: aBotsRun({ id: 'r2', status: 'completed' }) }),
        working({ id: 'e', ...ended(T0 - HOUR) })
      )
      await lab.say({ requests: [asks('A'), asks('h-1', 'permission', { since: T0 - MINUTE })] })
      await lab.notices.service.notifyRunTerminal('r2', 'completed')
      await lab.clock.advance(5 * SECOND)
      assert.deepEqual(lab.titles, [])
      await lab.needs('permission', { requests: [asks('p-2', 'permission')] }, 'c')
      assert.deepEqual(lab.titles, ['Planner: Stock alerts needs your permission'])
    }],
    ['[R8-T20] a shell alerts as before', async () => {
      const lab = await new AlertLab().begin(aBot({ id: SID, name: 'storefront', agentType: 'shell', job: null, hold: 'app', state: 'running', look: 'working' }))
      lab.comes()
      await lab.say({ state: 'waiting-for-input', look: 'waiting', guessedWords: 'Overwrite? (y/n)' })
      assert.deepEqual(lab.notices.shown.map(({ title, body }) => [title, body]), [['storefront needs you', 'Overwrite? (y/n)']])
    }],
    ['[R8-T21] no alert has a word of what is asked', async () => {
      for (const job of ['planner', 'factory'] as const) {
        const lab = await aLab({ job })
        const questions = [{ header: SECRET, text: SECRET, several: false, choices: [{ label: SECRET, about: SECRET }] }]
        await lab.needs('permission', { guessedWords: SECRET, doing: SECRET, requests: [asks('p-1', 'permission', { about: 'command' })] })
        await lab.works()
        await lab.needs('question', { guessedWords: SECRET, requests: [asks('A', 'question', { questions })] })
        assert.ok(lab.titles.length >= 1)
        const { shown, service } = lab.notices
        assert.ok(!JSON.stringify([shown.map(({ title, body }) => [title, body]), service.list()]).includes(SECRET))
      }
    }],
    ['[R8-T22] the alerts have the agreed words', async () => {
      const lab = await new AlertLab().begin(
        working({ ...FACTORY }), working({ id: 'b', link: { ...LINK, title: 'Cart sync' } as SessionInfo['link'] }),
        working({ ...FACTORY, id: 'c', link: { ...LINK, title: 'Order history' } as SessionInfo['link'], run: aBotsRun() }),
        working({ id: 'd', name: 'Night shift', nameWithout: 'planner: stock-alerts' })
      )
      await lab.needs('permission', { requests: [asks('p-1', 'permission')] })
      await lab.needs('stopped-turn', {}, 'b')
      await lab.say({ look: 'resting', run: aBotsRun({ status: 'completed' }) }, 'c')
      await lab.needs('question', {}, 'd')
      assert.deepEqual(lab.titles, [
        'Factory: Stock alerts needs your permission', 'Planner: Cart sync is waiting for you', 'The run for Order history finished',
        'Planner: Night shift is waiting for you'
      ])
    }],
    ['[R8-T23] a click leads to where the bot can be helped', async () => {
      const lab = await new AlertLab().begin(working({ id: 'p' }), working({ ...FACTORY, id: 'f', run: aBotsRun() }), working({ ...FACTORY, id: 'q' }), ...three())
      await lab.needs('question', {}, 'p')
      await lab.say({ look: 'resting', run: aBotsRun({ status: 'completed' }) }, 'f')
      await lab.needs('question', { requests: [asks('A')] }, 'q')
      await lab.works('q')
      await lab.needs('question', { requests: [asks('B', 'question', { canAnswer: false })] }, 'q')
      for (const id of ['a', 'b']) await lab.say(ended(T0), id)
      await lab.clock.advance(5 * SECOND)
      for (const notice of lab.notices.shown) notice.click()
      assert.deepEqual(lab.notices.asked, [
        { sessionRef: 'p' }, { sessionRef: 'f' }, { bots: { view: 'crew', id: 'q' } }, { sessionRef: 'q' }, { bots: { view: 'crew' } }
      ])
    }],
    ['a paused run leads to the card when it can be answered there', async () => {
      const lab = await new AlertLab().begin(...['a', 'b'].map((id) => working({ ...FACTORY, id, isFollowed: id === 'a' || undefined, run: aBotsRun({ id }) })))
      for (const id of ['a', 'b']) await lab.needs('run-paused', { state: 'idle', run: aBotsRun({ id, paused: true, pausedAt: stamp(T0) }) }, id)
      for (const notice of lab.notices.shown) notice.click()
      assert.deepEqual(lab.notices.asked, [{ bots: { view: 'crew', id: 'a' } }, { sessionRef: 'b' }])
    }],
    ['a run is called by the name of its feature', async () => {
      const run = aBotsRun({ status: 'completed', feature: 'stock-alerts' })
      const [own, other] = [LINK, { ...LINK, kind: 'epic', feature: undefined, title: 'Store Ops' } as typeof LINK]
      const told = async (link: typeof LINK): Promise<string[]> => {
        const lab = await aLab({ ...FACTORY, link, run: aBotsRun() })
        await lab.notices.service.notifyRunTerminal('r1', 'completed', 'Stock alerts')
        return [...lab.titles, alertWords(aBot({ job: 'factory', link, run }), 'finished').title]
      }
      assert.deepEqual(await told(own), ['The run for Stock alerts finished', 'The run for Stock alerts finished'])
      assert.deepEqual(await told(other), ['The run for Stock alerts finished', 'The run for stock-alerts finished'])
      assert.match(readFileSync(join(DESKTOP_ROOT, 'src/main/index.ts'), 'utf8'), /const called = feature\?\.name \?\? slug/)
    }],
    ['a failed run of a bot that the app holds needs the user and alerts once', async () => {
      let status: 'running' | 'failed' = 'running'
      const own = aBot({ id: 'app-1', job: 'factory', agentType: 'factory', hold: 'app', state: 'idle', since: T0, spawnedAt: T0 - HOUR })
      const lab = new Lab(account, {
        app: appSessions([own], { processOf: () => 700 }),
        runs: { activeOf: async () => [], shownOf: async () => aBotsRun({ id: 'r1', status, reason: 'No contract' }) }
      })
      lab.process(700)
      await lab.begin()
      lab.write(SID, { type: 'factory', connection: 'not_connected', helper: null, agent: { name: 'claude', pid: 700, start: 700, boot: 'boot-a' }, status: { state: 'unknown', kind: null, source: 'none', since: stamp(T0) } })
      const notices = new Notices(() => lab.directory.list())
      await notices.service.botsChanged()
      status = 'failed'
      lab.directory.runsChanged()
      await notices.service.notifyRunTerminal('r1', 'failed', 'Stock alerts')
      await notices.service.botsChanged()
      const [bot] = await lab.directory.list()
      assert.deepEqual([bot.need, notices.titles.length], ['run-failed', 1], notices.titles.join())
      await lab.directory.dismiss(['app-1'])
      assert.equal((await lab.directory.list())[0].need, null)
    }],
    ['a run that fails seconds after its bot started still needs the user, and an old failed index does not', async () => {
      const start = { job: 'factory', agentType: 'factory', hold: 'app', state: 'idle', spawnedAt: T0, since: T0 + 12 * SECOND } as const
      const lab = new Lab(account, {
        app: appSessions([aBot({ ...start, id: 'app-1' })], { processOf: () => 700 }),
        runs: { activeOf: async () => [], shownOf: async ({ id }) => (id === SID ? aBotsRun({ id: 'r1', status: 'failed' }) : undefined) },
        indexFailure: async () => 'The run was given up.'
      })
      lab.process(700)
      await lab.begin()
      const times = { started_at: stamp(T0), status: { state: 'idle', kind: null, source: 'agent', since: stamp(T0 + 12 * SECOND) } }
      lab.write(SID, { type: 'factory', connection: 'not_connected', helper: null, agent: { name: 'claude', pid: 700, start: 700, boot: 'boot-a' }, ...times })
      lab.write(OTHER, { ...lab.live(), ...times, type: 'index', link: { kind: 'project', project: 'storefront', store: STORE, did: [] } })
      const needs = new Map((await lab.directory.list()).map(({ id, need }) => [id, need]))
      assert.deepEqual([needs.get('app-1'), needs.get(OTHER)], ['run-failed', null])
    }],
    ['[R8-T24] an alert is taken away when its wait is over', async () => {
      const lab = await aLab(FACTORY)
      await lab.needs('question', { requests: [asks('A')] })
      assert.equal(lab.notices.service.getUnseenCount(), 1)
      await lab.works()
      assert.deepEqual([lab.notices.shown[0].isClosed, lab.notices.cleared.length, lab.notices.service.getUnseenCount()], [true, 1, 0])
    }],
    ['[R8-T25] with alerts off nothing is raised', async () => {
      const lab = await new AlertLab('none').begin(working(FACTORY), working({ ...FACTORY, id: 'b', run: aBotsRun() }), ...three().slice(0, 1).map((bot) => ({ ...bot, id: 'c' })))
      await lab.needs('permission', { requests: [asks('p-1', 'permission')] })
      await lab.needs('run-paused', { run: aBotsRun({ paused: true, pausedAt: stamp(T0) }) }, 'b')
      await lab.say({ look: 'resting', need: null, run: aBotsRun({ status: 'completed' }) }, 'b')
      await lab.say(ended(T0), 'c')
      await lab.clock.advance(5 * SECOND)
      await lab.notices.service.notifyRunPaused('r7', { paused_at: null })
      await lab.notices.service.notifyRunTerminal('r8', 'completed')
      assert.deepEqual([lab.titles, lab.notices.service.list()], [[], []])
    }],
    ['[R8-T26] the setting for waits only raises no finish', async () => {
      const lab = await aLab({ ...FACTORY, run: aBotsRun() }, 'waitingOnly')
      await lab.say({ look: 'resting', run: aBotsRun({ status: 'completed' }) })
      await lab.notices.service.notifyRunTerminal('r8', 'completed')
      await lab.needs('permission', { requests: [asks('p-1', 'permission')] })
      assert.deepEqual(lab.titles, ['Factory: Stock alerts needs your permission'])
    }],
    ['[R8-T27] a new installation tells about everything and shows no notice', async () => {
      const store = aStore()
      assert.deepEqual(await modeOf(store.open()), ['all', false])
      assert.equal(store.file().notificationDefaults, 2)
    }],
    ['[R8-T28] an old setting for waits only is changed once and the user is told', async () => {
      const store = aStore(old('waitingOnly', { scrollbackRingSize: 77 }))
      assert.deepEqual(await modeOf(store.open()), ['all', true])
      const { notificationDefaults, notificationPolicy, notificationNotice, scrollbackRingSize } = store.file()
      assert.deepEqual([notificationDefaults, notificationPolicy, notificationNotice, scrollbackRingSize], [2, { mode: 'all' }, true, 77])
    }],
    ['[R8-T29] the old settings all and none stay', async () => {
      for (const mode of ['all', 'none'] as const) {
        const store = aStore(old(mode))
        assert.deepEqual(await modeOf(store.open()), [mode, false])
        assert.equal(store.file().notificationDefaults, 2)
      }
    }],
    ['[R8-T30] a choice made afterwards is not changed again', async () => {
      const store = aStore(old('waitingOnly'))
      await store.open().set({ notificationNotice: false, notificationPolicy: { mode: 'waitingOnly' } })
      for (let start = 0; start < 2; start += 1) assert.deepEqual(await modeOf(store.open()), ['waitingOnly', false])
    }],
    ['[R8-T31] the notice stays until it is closed', async () => {
      const store = aStore(old('waitingOnly'))
      await store.open().get()
      const again = store.open()
      assert.equal((await again.get()).notificationNotice, true)
      assert.equal((await again.set({ defaultCwd: '/tmp' })).notificationNotice, true)
      await again.set({ notificationNotice: false })
      assert.deepEqual(await modeOf(store.open()), ['all', false])
    }],
    ['[R8-T32] a broken notification setting is read as the default', async () => {
      const broken = await aStore(old(7, { scrollbackRingSize: 77 })).open().get()
      assert.deepEqual([broken.notificationPolicy.mode, broken.scrollbackRingSize, broken.notificationNotice], ['all', 77, false])
      const store = aStore(old('none', { notificationDefaults: 'two', scrollbackRingSize: 77 }))
      const { notificationPolicy, scrollbackRingSize } = await store.open().get()
      assert.deepEqual([notificationPolicy.mode, scrollbackRingSize, store.file().notificationDefaults], ['none', 77, 2])
    }],
    ['[R8-T33] settings that cannot be read do not stop the watching', async () => {
      let isBroken = false
      const lab = await new AlertLab('all', async () => {
        if (isBroken) throw new Error('cannot be read')
        return DEFAULT_SETTINGS
      }).begin(working(FACTORY), working({ ...FACTORY, id: 'b' }))
      isBroken = true
      await lab.needs('question', { requests: [asks('A')] })
      isBroken = false
      await lab.needs('question', { requests: [asks('B')] }, 'b')
      assert.ok(lab.notices.service.list().some(({ sessionRef }) => sessionRef === 'b'))
    }]
  ]
}
