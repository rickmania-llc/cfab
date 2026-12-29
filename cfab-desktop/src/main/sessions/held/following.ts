// Follows the bots of this computer: one connection to each helper that can tell what its bot asks, and back again.

import { randomUUID } from 'node:crypto'
import { AWAY, BUSY_ANSWERING, GONE_BEFORE, REPLACED, UNKNOWN_WHETHER, notSentText } from '../../../shared/bots/botText'
import { cleanAnswer, helpersOf, momentOf, requestsOf } from '../../../shared/bots/requests'
import { asArray, asNumber, asObject, asString } from '../../../shared/guards'
import { makerOf } from '../../../shared/bots/steps'
import type { BotHelper, BotRequest, BotStep, TouchedFiles } from '../../../shared/ipc'
import type { Clock } from './clock'
import { HelperConnection, type Connect } from './HelperConnection'
import { ANSWER_WAIT_MS, CONNECT_AGAIN_AT_MS, FOLLOW_AGAIN_EVERY_MS, HELPER_MIN_PROTO, HELPER_PROTO } from './limits'
import { message, type Message } from './wire'

export const FOLLOWS = 'requests'

/** What a helper last said about its bot. */
export interface LiveBot {
  /** As in the record. */
  status: Record<string, unknown> | null
  requests: BotRequest[]
  helpers: BotHelper[]
  /** What the newest of them writes for a planner. */
  making: BotStep | null
  /** Since when that helper agent runs. */
  makingSince?: number
  /** Somebody is at the bot, in whatever terminal. */
  at: boolean
  lastInputAt: string | null
}

export interface FollowingDeps {
  clock: Clock
  connect: Connect
  version: string
  /** The session's socket while its helper runs, and nobody else can have made it. */
  socketOf: (id: string) => string | null
  onChanged: () => void
}

interface Waiting {
  answered: (why: string | null) => void
  stop: () => void
}

interface Followed {
  /** Tells one helper of a bot from the next. */
  helper: string
  connection: HelperConnection | null
  /** Its helper is too old to be followed. */
  isOlder: boolean
  live: LiveBot | null
  tries: number
  stopNext: () => void
  waiting: Map<string, Waiting>
  files: ((files: TouchedFiles | null) => void)[]
}

export function liveOf(told: Message): LiveBot {
  const maker = makerOf(asArray(told.agents).map((each) => ({ type: asString(asObject(each)?.type) ?? '', since: momentOf(asObject(each)?.since) })))
  return {
    status: asObject(told.status),
    requests: requestsOf(told.requests),
    helpers: helpersOf(told.agents),
    making: maker?.step ?? null,
    ...(maker ? { makingSince: maker.agent.since } : {}),
    at: told.at === true,
    lastInputAt: asString(told.last_input_at)
  }
}

function filesOf(told: Message): TouchedFiles {
  const files = asArray(told.files).flatMap((each) => {
    const found = asObject(each)
    const path = asString(found?.path)
    return path ? [{ path, count: asNumber(found?.count) ?? 1, at: momentOf(found?.at) }] : []
  })
  return { since: momentOf(told.since), files }
}

export class Following {
  private readonly deps: FollowingDeps
  private readonly bots = new Map<string, Followed>()

  constructor(deps: FollowingDeps) {
    this.deps = deps
  }

  /** Follows these bots and no other; each comes with what tells its helper from the one before. */
  follow(bots: Map<string, string>): void {
    for (const [id, bot] of this.bots) if (bots.get(id) !== bot.helper) this.leave(id, bot)
    for (const [id, helper] of bots) {
      if (this.bots.has(id)) continue
      const bot: Followed = {
        helper, connection: null, isOlder: false, live: null, tries: 0, stopNext: () => {}, waiting: new Map(), files: []
      }
      this.bots.set(id, bot)
      this.connect(id, bot)
    }
  }

  of(id: string): LiveBot | null {
    return this.bots.get(id)?.live ?? null
  }

  /** Its helper is being asked and has not answered yet. */
  isAwaited(id: string): boolean {
    const bot = this.bots.get(id)
    return bot !== undefined && bot.live === null && !bot.isOlder
  }

  /** Its helper has said that it cannot be followed. */
  isOlder(id: string): boolean {
    return this.bots.get(id)?.isOlder ?? false
  }

  /** Resolves with null when the answer went to its question, or with why not. */
  async answer(id: string, requestId: string, given: unknown): Promise<string | null> {
    const bot = this.bots.get(id)
    if (!bot?.live || !bot.connection) return AWAY
    const open = bot.live.requests
    if (!open.some((request) => request.id === requestId)) return open.length > 0 ? REPLACED : GONE_BEFORE
    if (bot.waiting.has(requestId)) return BUSY_ANSWERING
    const answer = cleanAnswer(given)
    if (!answer) return notSentText('unclear', 'answer')
    return this.send(bot, 'answer', requestId, { request: requestId, answer })
  }

  async reply(id: string, text: string): Promise<string | null> {
    const bot = this.bots.get(id)
    if (!bot?.live || !bot.connection) return AWAY
    const reply = randomUUID()
    return this.send(bot, 'reply', reply, { reply, text })
  }

  /** Null when nobody can say. */
  async files(id: string): Promise<TouchedFiles | null> {
    const bot = this.bots.get(id)
    const { live, connection } = bot ?? {}
    if (!bot || !live || !connection) return null
    return new Promise((resolve) => {
      if (bot.files.push(resolve) === 1) connection.say('files')
    })
  }

  private send(bot: Followed, what: 'answer' | 'reply', id: string, fields: Record<string, unknown>): Promise<string | null> {
    return new Promise((resolve) => {
      const done = (why: string | null): void => {
        bot.waiting.get(id)?.stop()
        bot.waiting.delete(id)
        resolve(why)
      }
      const stop = this.deps.clock.after(ANSWER_WAIT_MS, () => done(UNKNOWN_WHETHER))
      bot.waiting.set(id, { stop, answered: (why) => done(why === null ? null : why === UNKNOWN_WHETHER ? why : notSentText(why, what)) })
      bot.connection?.say(what, fields)
    })
  }

  private connect(id: string, bot: Followed): void {
    const socket = this.deps.socketOf(id)
    if (socket === null) return this.connectLater(id, bot)
    const hello = message('hello', {
      proto: HELPER_PROTO, min_proto: HELPER_MIN_PROTO, client: 'desktop', version: this.deps.version, role: 'control'
    })
    bot.connection = new HelperConnection(this.deps.connect, socket, hello, this.deps.clock, {
      welcome: (told) => {
        if (!asArray(told.features).includes(FOLLOWS)) return this.isTooOld(bot)
        bot.connection?.say('follow')
      },
      refused: () => this.isTooOld(bot),
      told: (told) => this.heard(bot, told),
      output: () => {},
      broken: () => {
        this.lost(bot)
        this.connectLater(id, bot)
        this.deps.onChanged()
      }
    })
  }

  private connectLater(id: string, bot: Followed): void {
    const [at, before] = [CONNECT_AGAIN_AT_MS[bot.tries], CONNECT_AGAIN_AT_MS[bot.tries - 1] ?? 0]
    bot.tries += 1
    bot.stopNext = this.deps.clock.after(at === undefined ? FOLLOW_AGAIN_EVERY_MS : at - before, () => this.connect(id, bot))
  }

  private isTooOld(bot: Followed): void {
    bot.isOlder = true
    bot.connection?.leave()
    bot.connection = null
    this.deps.onChanged()
  }

  private heard(bot: Followed, told: Message): void {
    if (told.t === 'live') {
      bot.live = liveOf(told)
      bot.tries = 0
      this.deps.onChanged()
    } else if (told.t === 'answered') {
      const waiting = bot.waiting.get(asString(told.id) ?? '')
      waiting?.answered(told.is_sent === true ? null : (asString(told.why) ?? ''))
    } else if (told.t === 'files') {
      const files = filesOf(told)
      for (const resolve of bot.files.splice(0)) resolve(files)
    }
  }

  /** What was sent may have arrived or not, so it is never sent again. */
  private lost(bot: Followed): void {
    bot.connection = null
    bot.live = null
    for (const { answered } of [...bot.waiting.values()]) answered(UNKNOWN_WHETHER)
    for (const resolve of bot.files.splice(0)) resolve(null)
  }

  private leave(id: string, bot: Followed): void {
    this.bots.delete(id)
    bot.stopNext()
    bot.connection?.leave()
    this.lost(bot)
  }
}
