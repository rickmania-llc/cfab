import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { comparable, requestsOf } from '../../src/shared/bots/requests'
import { FOLLOWS, liveOf } from '../../src/main/sessions/held/following'
import type { BotAnswer, BotNeed, SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { appSessions, Lab, settled, type LabOptions } from './doubles'
import { aBot, DESKTOP_ROOT, HOUR, requestMessages, requestWelcome, SECOND, stamp, T0 } from './fixtures'
import { HandWindow, MadeUpHelper, spoken, type HelperSide } from './madeUpHelper'
import type { Definition } from './runner'
import { openView } from './viewLab'

type Json = Record<string, unknown>

const ONE = '1111111111111111'
const TWO = '2222222222222222'
const THREE = '3333333333333333'
const SECRET = 'zebra-4711'
const status = (state: string, kind: string | null = null, since = T0): Json => ({ state, kind, report: state, source: 'agent', since: stamp(since) })
export const aQuestion = (id = 'q-1', text = 'Which colour?', over: Json = {}): Json => ({
  request: id, kind: 'question', of: null, since: T0 / 1000, can_answer: true, why: null, ...over,
  input: { questions: [{ header: 'Colour', text, several: false, choices: [{ label: 'Red', about: 'Like the shop' }, { label: 'Green', about: '' }] }] }
})
export const aPermission = (id = 'p-1', text = 'make test', over: Json = {}): Json => ({
  request: id, kind: 'permission', input: { text, about: 'command' }, of: null, since: T0 / 1000, can_answer: true, why: null, ...over
})
const CHOICE: BotAnswer = { questions: [{ choices: [1], own: null }] }

export const newHelper = (): MadeUpHelper => new MadeUpHelper({ answer: spoken('welcome', { features: ['requests'] }) })

/** The connection that follows, which is no view's. */
export const following = (helper: MadeUpHelper): HelperSide[] =>
  helper.sides.filter((side) => side.messages('hello')[0]?.role === 'control')

export function lastFollowing(helper: MadeUpHelper): HelperSide {
  const side = following(helper).at(-1)
  assert.ok(side, 'nobody follows')
  return side
}

export function live(over: Json = {}): Json {
  return { status: status('working'), requests: [], agents: [], at: false, last_input_at: null, ...over }
}

/** Several bots in one directory, each followed. */
export class FollowLab {
  readonly lab: Lab
  readonly helpers = new Map<string, MadeUpHelper>()

  constructor(account: ThrowawayAccount, options: LabOptions = {}) {
    this.lab = new Lab(account, { follows: true, looksForInput: true, ...options })
  }

  async bots(records: Record<string, Json>, helper: () => MadeUpHelper = newHelper): Promise<this> {
    await this.lab.begin()
    for (const [id, over] of Object.entries(records)) this.helpers.set(id, this.lab.bot(id, over, helper()))
    this.lab.store.readAll()
    await this.lab.clock.advance(SECOND)
    return this
  }

  helper(id = ONE): MadeUpHelper {
    const helper = this.helpers.get(id)
    assert.ok(helper)
    return helper
  }

  side(id = ONE): HelperSide {
    return lastFollowing(this.helper(id))
  }

  async live(over: Json, id = ONE): Promise<void> {
    this.side(id).tell('live', live(over))
    await this.lab.clock.advance(SECOND)
  }

  async becomes(over: Json, id = ONE): Promise<void> {
    const record = this.lab.store.get(id)
    this.lab.write(id, { ...record, revision: Number(record?.revision) + 1, ...over })
    await this.lab.clock.advance(SECOND)
  }

  async bot(id = ONE): Promise<SessionInfo> {
    const found = (await this.lab.directory.list()).find((bot) => bot.id === id)
    assert.ok(found, `${id} is not in the list`)
    return found
  }
}

export function requestChecks(account: ThrowawayAccount): Definition[] {
  const followed = (type: string | null = 'factory', over: Json = {}, options: LabOptions = {}): Promise<FollowLab> =>
    new FollowLab(account, options).bots({ [ONE]: { type, ...over } })
  const asking = async (requests: Json[], type: string | null = 'factory', kind = 'question'): Promise<FollowLab> => {
    const lab = await followed(type)
    await lab.live({ status: status('waiting', kind), requests })
    return lab
  }
  const ids = async (lab: FollowLab): Promise<string[]> => (await lab.bot()).requests.map(({ id }) => id)

  return [
    ['the app follows a helper by the word that the runtime says in its welcome', () => {
      assert.deepEqual(requestWelcome().features, [FOLLOWS])
    }],
    ['[R6-T1] each live bot whose helper knows requests is followed with one connection', async () => {
      const lab = await new FollowLab(account).bots({ [ONE]: {}, [TWO]: { type: 'factory' }, [THREE]: { type: null } })
      const ended = lab.lab.bot('eeeeeeeeeeeeeeee', { ended: { at: stamp(T0), how: 'ended', cause: 'exit', exit_code: 0, signal: null } }, newHelper())
      lab.lab.store.readAll()
      await lab.lab.clock.advance(20 * SECOND)
      for (const helper of lab.helpers.values()) {
        assert.equal(helper.sides.length, 1)
        assert.deepEqual(helper.side.messages().map(({ t }) => t), ['hello', 'follow'])
        assert.equal(helper.side.messages('hello')[0].role, 'control')
      }
      assert.equal(ended.sides.length, 0)
    }],
    ['[R6-T2] a bot with an older helper is looked at as before', async () => {
      const lab = await new FollowLab(account).bots({ [ONE]: {} }, () => new MadeUpHelper())
      await lab.lab.clock.advance(20 * SECOND)
      const { sides } = lab.helper()
      assert.ok(sides.every((side) => side.messages('follow').length === 0))
      assert.deepEqual(sides.map(({ isClosed }) => isClosed), [true, false])
      const asked = sides[1].messages('info').length
      assert.ok(asked >= 4 && asked <= 6, String(asked))
      sides[1].say('info', { windows: { open: 1, last_input_at: stamp(T0 + SECOND) } })
      assert.equal((await lab.bot()).need, null)
    }],
    ['[R6-T2] typing in a followed bot after its stop makes the stop seen, without being asked for', async () => {
      const lab = await followed('planner')
      await lab.live({ status: status('idle'), last_input_at: stamp(T0) })
      assert.equal((await lab.bot()).need, 'stopped-turn')
      await lab.live({ status: status('idle'), last_input_at: stamp(T0 + SECOND) })
      assert.equal((await lab.bot()).need, null)
      assert.deepEqual([lab.helper().sides.length, lab.side().messages('info').length], [1, 0])
    }],
    ['[R6-T3] a broken connection is made again and brings the state anew', async () => {
      const lab = await asking([aQuestion()])
      lab.side().breakOff()
      await settled()
      assert.deepEqual(await ids(lab), [])
      await lab.lab.clock.advance(SECOND)
      assert.deepEqual(lab.helper().sides.map(({ isClosed }) => isClosed), [true, false])
      await lab.live({ status: status('waiting', 'question'), requests: [aQuestion('q-2')] })
      assert.deepEqual(await ids(lab), ['q-2'])
    }],
    ['[R6-T3] a helper that lives is tried again and again', async () => {
      const lab = await followed()
      lab.helper().takes = false
      lab.side().breakOff()
      await lab.lab.clock.advance(20 * SECOND)
      const tried = lab.helper().sides.length
      assert.ok(tried >= 5 && tried <= 9, String(tried))
      lab.helper().takes = true
      await lab.lab.clock.advance(6 * SECOND)
      assert.equal(lab.side().isClosed, false)
    }],
    ['[R6-T4] no connection stays after its bot', async () => {
      const lab = await followed()
      await lab.becomes({ ended: { at: stamp(T0 + 60 * SECOND), how: 'ended', cause: 'exit', exit_code: 0, signal: null } })
      await lab.lab.clock.advance(20 * SECOND)
      assert.deepEqual(lab.helper().sides.map(({ isClosed }) => isClosed), [true])
      const other = await followed()
      other.lab.directory.stop()
      other.lab.directory.changed()
      await other.lab.directory.list()
      await other.lab.clock.advance(20 * SECOND)
      assert.deepEqual(other.helper().sides.map(({ isClosed }) => isClosed), [true])
    }],
    ['[R6-T4] a bot that runs again with another helper is followed anew', async () => {
      const lab = await new FollowLab(account).bots({ [ONE]: {} }, () => new MadeUpHelper())
      const next = lab.lab.bot(ONE, {}, newHelper())
      lab.lab.store.readAll()
      await lab.lab.clock.advance(SECOND)
      assert.equal(lastFollowing(next).messages('follow').length, 1)
    }],
    ['[R6-T5] what helper agents ask is let go when the app quits', async () => {
      const lab = await asking([aPermission('p-1', 'make', { of: { id: 'h-1', type: 'x' } })], 'planner', 'permission')
      lab.lab.directory.stop()
      assert.equal(lab.side().isClosed, true)
      assert.equal(lab.side().messages('leave').length, 1)
      const main = readFileSync(join(DESKTOP_ROOT, 'src/main/index.ts'), 'utf8')
      assert.match(main, /app\.on\('before-quit',[^]*?botDirectory\.stop\(\)[^]*?\n\}\)/)
    }],
    ['[R6-T6] a request of a bot that works alone comes whole', async () => {
      const lab = await asking([aQuestion()])
      assert.deepEqual((await lab.bot()).requests, [{
        id: 'q-1', kind: 'question', text: 'Which colour?', about: null, ofHelper: false, since: T0, canAnswer: true, why: null,
        questions: [{ header: 'Colour', text: 'Which colour?', several: false, choices: [{ label: 'Red', about: 'Like the shop' }, { label: 'Green', about: '' }] }]
      }])
    }],
    ['[R6-T7] the question of a bot that works with the user reaches no window', async () => {
      const lab = await new FollowLab(account).bots({ [ONE]: { type: 'planner' }, [TWO]: { type: 'review' }, [THREE]: { type: null } })
      const collected: unknown[] = []
      for (const id of [ONE, TWO, THREE]) {
        await lab.live({ status: status('waiting', 'question'), requests: [aQuestion('q-1', SECRET)] }, id)
        const bot = await lab.bot(id)
        assert.deepEqual([bot.need, bot.requests], ['question', []] satisfies [BotNeed, unknown[]])
        const { directory } = lab.lab
        const answered = directory.answer(id, 'q-1', { questions: [{ choices: [7], own: null }] })
        lab.side(id).tell('answered', { id: 'q-1', is_sent: false, why: 'unclear' })
        collected.push(await answered, await directory.answer(id, 'q-2', CHOICE), directory.lastKnown(), await directory.listEnded())
      }
      collected.push(await lab.lab.directory.list())
      assert.ok(!JSON.stringify(collected).includes(SECRET))
    }],
    ['[R6-T8] the permission request of a planner is there', async () => {
      const lab = await asking([aPermission()], 'planner', 'permission')
      const [request] = (await lab.bot()).requests
      assert.deepEqual([request.kind, request.text, request.about, request.canAnswer], ['permission', 'make test', 'command', true])
    }],
    ['[R6-T9] what a window may have follows a change of the job', async () => {
      const lab = await asking([aQuestion()])
      await lab.becomes({ type: 'planner' })
      assert.deepEqual(await ids(lab), [])
      await lab.becomes({ type: 'factory' })
      assert.deepEqual(await ids(lab), ['q-1'])
    }],
    ['[R6-T10] a request without its text says so', () => {
      for (const kind of ['question', 'permission']) {
        const [request] = requestsOf([{ ...aQuestion(), kind, input: null, can_answer: false, why: 'too_long' }])
        assert.deepEqual([request.text, request.questions, request.canAnswer, request.why], [null, [], false, 'too_long'])
      }
    }],
    ['[R6-T11] a request of an unknown form can be answered by nobody and breaks nothing', async () => {
      const broken = { ...aQuestion('q-3'), input: { questions: [{ header: '', text: 'x', several: false, choices: 'none' }] } }
      const lab = await asking([{ ...aQuestion(), request: undefined }, { ...aQuestion('q-2'), kind: 'dance' }, broken, 7 as never])
      const bot = await lab.bot()
      assert.equal(bot.need, 'question')
      assert.deepEqual(bot.requests.map(({ id, canAnswer }) => [id, canAnswer]), [['q-3', false]])
      assert.deepEqual([requestsOf('x'), liveOf({ t: 'live' })], [[], { status: null, requests: [], helpers: [], making: null, at: false, lastInputAt: null }])
    }],
    ['[R6-T12] helper agents are listed, and what one of them asks is marked', async () => {
      const lab = await followed()
      const agents = [{ id: 'h-1', type: 'x', title: 'Reads the cart', since: T0 / 1000 }, { id: 'h-2', type: 'x', title: 'Writes tests', since: T0 / 1000 + 5 }]
      await lab.live({ agents, requests: [aPermission('p-1', 'make', { of: { id: 'h-2', type: 'x' } })] })
      const bot = await lab.bot()
      assert.deepEqual(bot.helpers, [{ id: 'h-1', title: 'Reads the cart', since: T0 }, { id: 'h-2', title: 'Writes tests', since: T0 + 5000 }])
      assert.deepEqual(bot.requests.map(({ ofHelper }) => ofHelper), [true])
    }],
    ['[R6-T13] an answer goes out with the ID and the choices only', async () => {
      const lab = await asking([aQuestion()])
      const given = { ...CHOICE, text: 'Which colour?', extra: 1 } as unknown as BotAnswer
      const answered = lab.lab.directory.answer(ONE, 'q-1', given)
      await settled()
      assert.deepEqual(lab.side().messages('answer'), [{ t: 'answer', request: 'q-1', answer: CHOICE }])
      lab.side().tell('answered', { id: 'q-1', is_sent: true, why: null })
      assert.equal(await answered, null)
    }],
    ['[R6-T13] what is no answer is not sent', async () => {
      const lab = await asking([aQuestion()])
      for (const given of [null, {}, { questions: [] }, 'yes']) {
        assert.match(String(await lab.lab.directory.answer(ONE, 'q-1', given as never)), /does not fit/)
      }
      assert.equal(lab.side().messages('answer').length, 0)
    }],
    ['[R6-T14] each refusal comes back in words', async () => {
      const wanted: Record<string, string | RegExp> = {
        over: 'It was answered elsewhere.', typed: 'Someone typed in it, so nothing was sent.',
        not_shown: 'Its screen shows something else, so nothing was sent. Go to its desk.',
        busy: /Go to its desk\.$/, unclear: /Go to its desk\.$/, constructor: /Go to its desk\.$/
      }
      const lab = await asking([aQuestion()])
      for (const [why, words] of Object.entries(wanted)) {
        const answered = lab.lab.directory.answer(ONE, 'q-1', CHOICE)
        lab.side().tell('answered', { id: 'q-1', is_sent: false, why })
        const text = await answered
        if (typeof words === 'string') assert.equal(text, words)
        else assert.match(String(text), words)
      }
    }],
    ['[R6-T15] an answer for a request that another one has replaced says that', async () => {
      const lab = await asking([aQuestion('q-1')])
      await lab.live({ status: status('waiting', 'question'), requests: [aQuestion('q-2')] })
      assert.equal(await lab.lab.directory.answer(ONE, 'q-1', CHOICE), 'It was replaced by another question.')
      await lab.live({})
      assert.equal(await lab.lab.directory.answer(ONE, 'q-2', CHOICE), 'It was answered elsewhere.')
      assert.equal(lab.side().messages('answer').length, 0)
    }],
    ['[R6-T16] an answer is never sent a second time after a break', async () => {
      const lab = await asking([aQuestion()])
      const answered = lab.lab.directory.answer(ONE, 'q-1', CHOICE)
      await settled()
      const first = lab.side()
      first.breakOff()
      assert.equal(await answered, 'It is not known whether the answer arrived.')
      await lab.lab.clock.advance(SECOND)
      await lab.live({ status: status('waiting', 'question'), requests: [aQuestion()] })
      await lab.lab.clock.advance(20 * SECOND)
      assert.deepEqual(lab.helper().sides.map((side) => side.messages('answer').length), [1, 0])
    }],
    ['[R6-T16] a second answer to the same request is not sent while the first is on its way', async () => {
      const lab = await asking([aQuestion()])
      const first = lab.lab.directory.answer(ONE, 'q-1', CHOICE)
      assert.match(String(await lab.lab.directory.answer(ONE, 'q-1', CHOICE)), /on its way/)
      lab.side().tell('answered', { id: 'q-1', is_sent: true, why: null })
      assert.equal(await first, null)
      assert.equal(lab.side().messages('answer').length, 1)
      const never = lab.lab.directory.answer(ONE, 'q-1', CHOICE)
      await lab.lab.clock.advance(61 * SECOND)
      assert.equal(await never, 'It is not known whether the answer arrived.')
    }],
    ['[R6-T17] an answer while there is no connection is not kept for later', async () => {
      const lab = await asking([aQuestion()])
      lab.side().breakOff()
      assert.match(String(await lab.lab.directory.answer(ONE, 'q-1', CHOICE)), /nothing was sent/)
      await lab.lab.clock.advance(SECOND)
      await lab.live({ status: status('waiting', 'question'), requests: [aQuestion()] })
      assert.deepEqual(lab.helper().sides.map((side) => side.messages('answer').length), [0, 0])
    }],
    ['[R6-T18] a bot that is gone or not followed gives a reason', async () => {
      const lab = await followed()
      await lab.becomes({ ended: { at: stamp(T0 + 60 * SECOND), how: 'ended', cause: 'exit', exit_code: 0, signal: null } })
      lab.lab.bot(TWO, {}, new MadeUpHelper())
      lab.lab.store.readAll()
      await lab.lab.clock.advance(SECOND)
      const { directory } = lab.lab
      const alone = await new Lab(account).begin()
      for (const [asked, id] of [[directory, ONE], [directory, 'ffffffffffffffff'], [directory, TWO], [alone.directory, ONE]] as const) {
        assert.ok(await asked.answer(id, 'q-1', CHOICE))
        assert.ok(await asked.reply(id, 'resume'))
        assert.equal(await asked.files(id), null)
      }
    }],
    ['[R6-T19] a reply goes to the bot as text', async () => {
      const lab = await followed()
      await lab.live({ status: status('idle') })
      const replied = lab.lab.directory.reply(ONE, 'resume')
      await settled()
      const [sent, ...more] = lab.side().messages('reply')
      assert.deepEqual([sent.text, more], ['resume', []])
      lab.side().tell('answered', { id: sent.reply, is_sent: true, why: null })
      assert.equal(await replied, null)
    }],
    ['[R6-T20] the files a bot touched are read when asked', async () => {
      const lab = await followed()
      await lab.live({})
      const asked = Promise.all([lab.lab.directory.files(ONE), lab.lab.directory.files(ONE)])
      await settled()
      assert.equal(lab.side().messages('files').length, 1)
      const since = Date.parse('2026-12-26T14:02:00Z')
      lab.side().tell('files', { since: stamp(since), files: [{ path: '/w/a', count: 1, at: stamp(since + SECOND) }, { path: '/w/b', count: 3, at: stamp(since + HOUR) }, 7] })
      const files = { since, files: [{ path: '/w/a', count: 1, at: since + SECOND }, { path: '/w/b', count: 3, at: since + HOUR }] }
      assert.deepEqual(await asked, [files, files])
      const late = lab.lab.directory.files(ONE)
      await settled()
      lab.side().breakOff()
      assert.equal(await late, null)
    }],
    ['[R6-T21] a request that clears is gone within half a second', async () => {
      const lab = await asking([aQuestion()])
      const before = lab.lab.sentAt.length
      const at = lab.lab.clock.now()
      lab.side().tell('live', live())
      await lab.lab.clock.advance(SECOND)
      assert.equal(lab.lab.sentAt.length, before + 1)
      assert.ok(lab.lab.sentAt[before] - at <= 500)
      assert.deepEqual(await ids(lab), [])
    }],
    ['[R6-T22] a change that nobody sees tells nothing', async () => {
      const lab = await followed()
      const agents = [{ id: 'h-1', type: 'x', title: 'A', since: 1 }, { id: 'h-2', type: 'x', title: 'B', since: 1 }]
      await lab.live({ agents })
      const before = lab.lab.sentAt.length
      await lab.live({ agents, last_input_at: stamp(T0 + SECOND) })
      assert.equal(lab.lab.sentAt.length, before)
    }],
    ['[R6-T23] requests are compared by their ID', async () => {
      const lab = await followed()
      const before = lab.lab.sentAt.length
      for (let turn = 0; turn < 10; turn += 1) {
        lab.side().tell('live', live({ status: status('waiting', 'permission'), requests: [aPermission('p-1', 'x'.repeat(200 * 1024))] }))
        await lab.lab.clock.advance(100)
      }
      await lab.lab.clock.advance(SECOND)
      assert.equal(lab.lab.sentAt.length, before + 1)
      const bot = await lab.bot()
      assert.equal(bot.requests[0].text?.length, 200 * 1024)
      assert.ok(comparable(bot).length < 5000)
      assert.notEqual(comparable(bot), comparable({ ...bot, requests: [{ ...bot.requests[0], canAnswer: false }] }))
      const store = readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/botsStore.ts'), 'utf8')
      assert.match(store, /comparable\(old\) === comparable\(session\)/)
    }],
    ['[R6-T24] being there comes from the helper and from the view in front', async () => {
      const lab = await new FollowLab(account).bots({ [ONE]: {}, [TWO]: {}, [THREE]: {} })
      const window = new HandWindow()
      lab.lab.directory.windowFocused(window.contents)
      await openView(lab.lab, { id: ONE, window })
      await openView(lab.lab, { id: THREE, window, args: { seen: { isShown: false, isPageShown: true, isDocumentVisible: true } } })
      for (const [id, at] of [[ONE, false], [TWO, true], [THREE, false]] as const) await lab.live({ at }, id)
      assert.deepEqual([ONE, TWO, THREE].map((id) => lab.lab.directory.isAttended(id)), [true, true, false])
    }],
    ['[R6-T24] an open view tells its focus, so that its terminal gets what a helper agent asks', async () => {
      const lab = await followed()
      const window = new HandWindow()
      const view = await openView(lab.lab, { id: ONE, window })
      lab.lab.directory.focus(ONE, window.contents, true)
      assert.deepEqual(view.side.messages('focus').at(-1), { t: 'focus', focus: true })
    }],
    ['[R6-T25] a bot that the app holds itself has only the view', async () => {
      const none = (): void => {}
      const app = appSessions([aBot({ id: 'app-1', hold: 'app' })], { attachView: none, detachView: none })
      const lab = await new Lab(account, { follows: true, app }).begin()
      const window = new HandWindow()
      lab.directory.windowFocused(window.contents)
      lab.directory.attachView('app-1', window.contents, 'interactive')
      assert.equal(lab.directory.isAttended('app-1'), true)
      lab.gate.windowSeen(window.contents, false)
      assert.equal(lab.directory.isAttended('app-1'), false)
    }],
    ['[R6-T26] a stop is none while helper agents run', async () => {
      const lab = await followed('planner')
      await lab.live({ status: status('idle'), agents: [{ id: 'h-1', type: 'x', title: '', since: 1 }] })
      assert.deepEqual([(await lab.bot()).look, (await lab.bot()).need], ['working', null])
      await lab.live({ status: status('idle') })
      assert.deepEqual([(await lab.bot()).look, (await lab.bot()).need], ['waiting', 'stopped-turn'])
    }],
    ['[R6-T27] a planner that works while its background agents run is not waiting', async () => {
      const lab = await followed('planner')
      await lab.live({ agents: [{ id: 'h-1', type: 'x', title: '', since: 1 }, { id: 'h-2', type: 'x', title: '', since: 1 }] })
      assert.deepEqual([(await lab.bot()).look, (await lab.bot()).need], ['working', null])
    }],
    ['[R6-T28] a changed job leaves nothing of the job before', async () => {
      const lab = await followed('planner')
      await lab.live({ status: status('idle'), requests: [aQuestion()] })
      assert.deepEqual([(await lab.bot()).need, await ids(lab)], ['stopped-turn', []])
      await lab.becomes({ type: 'factory', earlier_types: ['planner'] })
      const bot = await lab.bot()
      assert.deepEqual([bot.job, bot.look, bot.need, bot.requests.length], ['factory', 'finished', null, 1])
    }],
    ['[R6-T29] an older helper\'s wait still shows its kind', async () => {
      const lab = await new FollowLab(account).bots({ [ONE]: { status: status('waiting', 'permission', T0 - SECOND) } }, () => new MadeUpHelper())
      const bot = await lab.bot()
      assert.deepEqual([bot.need, bot.since, bot.requests], ['permission', T0 - SECOND, []])
    }],
    ['[R6-T30] no text of a request is written to the console or into an error', async () => {
      const written: unknown[] = []
      const kept = { log: console.log, warn: console.warn, error: console.error }
      const keep = (...args: unknown[]): void => void written.push(...args.map((arg) => (arg instanceof Error ? `${arg.message} ${arg.stack}` : arg)))
      Object.assign(console, { log: keep, warn: keep, error: keep })
      try {
        const lab = await asking([aQuestion('q-1', SECRET)])
        const answered = lab.lab.directory.answer(ONE, 'q-1', { questions: [{ choices: [], own: SECRET }] })
        const replied = lab.lab.directory.reply(ONE, SECRET)
        lab.side().breakOff()
        written.push(await answered, await replied, await lab.lab.directory.answer(ONE, 'q-1', CHOICE).catch(keep))
      } finally {
        Object.assign(console, kept)
      }
      assert.ok(written.length > 0 && !JSON.stringify(written).includes(SECRET))
    }],
    ['[R6-T31] both sides know the same messages', async () => {
      const messages = requestMessages()
      assert.deepEqual([...new Set(messages.map(({ message }) => message.t))].sort(),
        ['answer', 'answered', 'decision', 'files', 'follow', 'held', 'live', 'reply', 'request', 'work'])
      const lab = await followed()
      const { side } = lab.helper()
      for (const { from, message } of messages) if (from === 'helper') side.tell(message.t)
      await lab.lab.clock.advance(SECOND)
      const bot = await lab.bot()
      assert.deepEqual([bot.look, bot.need], ['waiting', 'permission'])
      assert.deepEqual(bot.requests.map(({ id, ofHelper, about, canAnswer }) => [id, ofHelper, about, canAnswer]),
        [['b1b2c3d4e5f60718', true, 'command', true], ['a1b2c3d4e5f60718', false, null, true]])
      assert.deepEqual(bot.helpers.map(({ title }) => title), ['Reads the cart'])
      const sent = messages.filter(({ from, message }) => from === 'control' && ['answer', 'reply', 'files', 'follow'].includes(message.t))
      void lab.lab.directory.answer(ONE, 'a1b2c3d4e5f60718', CHOICE)
      void lab.lab.directory.answer(ONE, 'b1b2c3d4e5f60718', { allow: true })
      void lab.lab.directory.reply(ONE, 'resume')
      void lab.lab.directory.files(ONE)
      await settled()
      const known = (each: Json): Json => (each.t === 'reply' ? { ...each, reply: '' } : each)
      assert.deepEqual(side.messages().filter(({ t }) => t !== 'hello').map(known), sent.map(({ message }) => known(message)))
    }]
  ]
}
