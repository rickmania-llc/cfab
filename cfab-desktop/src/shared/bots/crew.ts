// Groups, orders and counts of bots, the same on every screen.

import type { BotLook, SessionInfo } from '../ipc'
import { STRIP_POINTER_RESTS_MS } from '../sessionLimits'
import { botRule } from './botStatus'
import { canRest } from './botText'

export interface BotCounts {
  bots: number
  needYou: number
}

export function isBot(session: Pick<SessionInfo, 'agentType'>): boolean {
  return session.agentType !== 'shell'
}

/** Several bots can register in one second, so the ID decides between them. */
export function byPlace(one: Pick<SessionInfo, 'place' | 'id'>, other: Pick<SessionInfo, 'place' | 'id'>): number {
  return one.place - other.place || (one.id < other.id ? -1 : one.id > other.id ? 1 : 0)
}

export function countBots(sessions: readonly Pick<SessionInfo, 'agentType' | 'look' | 'need'>[]): BotCounts {
  const bots = sessions.filter((session) => isBot(session) && session.look !== 'ended')
  return { bots: bots.length, needYou: bots.filter((bot) => bot.need !== null).length }
}

export type CrewGroupKey = 'needs-you' | 'working' | 'finished' | 'resting' | 'not-connected'

export interface CrewGroup {
  key: CrewGroupKey
  name: string
  bots: SessionInfo[]
}

type Order = (one: SessionInfo, other: SessionInfo) => number
const longestFirst: Order = (one, other) => one.since - other.since || byPlace(one, other)
const latestFirst: Order = (one, other) => other.since - one.since || byPlace(one, other)

const GROUPS: { key: CrewGroupKey; name: string; has: (bot: SessionInfo) => boolean; order: Order }[] = [
  { key: 'needs-you', name: 'Needs you', has: ({ need }) => need !== null, order: longestFirst },
  { key: 'working', name: 'Working', has: ({ look }) => look === 'working', order: longestFirst },
  { key: 'finished', name: 'Finished', has: ({ look }) => look === 'finished', order: latestFirst },
  { key: 'resting', name: 'Resting', has: ({ look }) => look === 'resting', order: latestFirst },
  { key: 'not-connected', name: 'Not connected', has: ({ look }) => look === 'not-connected', order: byPlace }
]

/** The groups of Crew that have a bot, and `Needs you` also when only finished runs wait there. */
export function crewGroups(sessions: readonly SessionInfo[], reviews = 0): CrewGroup[] {
  const bots = sessions.filter(isBot)
  return GROUPS.map(({ key, name, has, order }) => ({ key, name, bots: bots.filter(has).sort(order) })).filter(({ key, bots: own }) => own.length > 0 || (key === 'needs-you' && reviews > 0))
}

/** The number beside a group. The finished runs are no bots, so no other count has them. */
export function groupCount({ key, bots }: CrewGroup, reviews: number): number {
  return bots.length + (key === 'needs-you' ? reviews : 0)
}

const WEEK_MS = 7 * 24 * 60 * 60 * 1000
const FACES_SHOWN = 3
const ENDED_SHOWN = 100

const endOf = (session: SessionInfo): number => session.ended?.at ?? session.since

export interface EndedLine {
  text: string
  link: string
  /** The bots that ended last. */
  faces: SessionInfo[]
}

/** The line below the groups; null while no bot has ever ended. */
export function endedLine(ended: readonly SessionInfo[], now: number): EndedLine | null {
  if (ended.length === 0) return null
  const lately = ended.filter((bot) => now - endOf(bot) <= WEEK_MS).sort((one, other) => endOf(other) - endOf(one))
  if (lately.length === 0) return { text: 'No bot ended this week.', link: 'Find an older one', faces: [] }
  const count = lately.length === 1 ? '1 bot' : `${lately.length} bots`
  return { text: `${count} ended this week.`, link: 'Find one and reopen it', faces: lately.slice(0, FACES_SHOWN) }
}

/** The first *pages* pages of the ended bots. */
export function endedPage(ended: readonly SessionInfo[], pages: number): { bots: SessionInfo[]; hasMore: boolean } {
  const shown = pages * ENDED_SHOWN
  return { bots: ended.slice(0, shown), hasMore: ended.length > shown }
}

/** The face in the table of ended bots: how it ended stays true after the user has dealt with it. */
export function tableLook({ ended }: Pick<SessionInfo, 'ended'>): BotLook {
  return ended?.how === 'unexpected' && ended.cause !== 'gone' ? 'stopped' : 'ended'
}

export function isOver({ look }: Pick<SessionInfo, 'look'>): boolean {
  return look === 'ended' || look === 'stopped'
}

/** It has said what it wanted to say. The user can go on with it, and so can another bot. */
export function isWaitingAfterTurn({ look, need }: Pick<SessionInfo, 'look' | 'need'>): boolean {
  return look === 'waiting' && need === 'stopped-turn'
}

/** It works or has asked something, so nobody else may end it. */
export function isInTheMiddle({ look, need, requests }: Pick<SessionInfo, 'look' | 'need' | 'requests'>): boolean {
  return look === 'working' || requests.length > 0 || need === 'permission' || need === 'question' || need === 'auth'
}

export type BotAction = 'open' | 'pop-out' | 'reopen' | 'work' | 'change-work' | 'rename' | 'rest' | 'end'

const ACTIONS: { key: BotAction; label: string; fits: (bot: SessionInfo) => boolean }[] = [
  { key: 'open', label: 'Open', fits: (bot) => botRule(bot).isOpenable },
  { key: 'pop-out', label: 'Pop out', fits: (bot) => botRule(bot).isOpenable },
  { key: 'reopen', label: 'Reopen', fits: (bot) => isOver(bot) && bot.canReopen },
  { key: 'work', label: 'Go to its work', fits: ({ link }) => link?.here === true && link.inBranch },
  { key: 'change-work', label: 'Change its work', fits: isBot },
  { key: 'rename', label: 'Rename', fits: isBot },
  { key: 'rest', label: 'Set to resting', fits: ({ look, need }) => look === 'finished' || canRest(need) },
  { key: 'end', label: 'End', fits: (bot) => botRule(bot).isEndable }
]

/** What can be done with a bot, in the order of its menu. */
export function botMenu(bot: SessionInfo): { key: BotAction; label: string }[] {
  return ACTIONS.filter(({ fits }) => fits(bot)).map(({ key, label }) => ({ key, label }))
}

/** The tiles of the Wall: a bot that stopped has no picture any more. */
export function wallOrder(sessions: readonly SessionInfo[]): SessionInfo[] {
  const rank = ({ need, look }: SessionInfo): number => (need !== null ? 0 : look === 'not-connected' ? 2 : 1)
  return sessions.filter((session) => isBot(session) && !isOver(session)).sort((one, other) =>
    rank(one) - rank(other) || (rank(one) === 0 ? longestFirst(one, other) : byPlace(one, other)))
}

/** Whether something that the user types would help it on. */
export function hasAnswer(bot: Pick<SessionInfo, 'need' | 'look'>): boolean {
  return bot.need !== null && botRule(bot).isOpenable
}

export type StripGroupKey = CrewGroupKey | 'shells'

export interface StripGroup {
  key: StripGroupKey
  sessions: SessionInfo[]
}

const STRIP_GROUPS: StripGroupKey[] = ['needs-you', 'working', 'finished', 'resting', 'not-connected', 'shells']

function stripGroupOf(session: SessionInfo): StripGroupKey {
  if (!isBot(session)) return 'shells'
  if (session.need !== null) return 'needs-you'
  if (session.look === 'working' || session.look === 'finished') return session.look
  return session.look === 'not-connected' || isOver(session) ? 'not-connected' : 'resting'
}

/** The groups of the right bar that have a face. An ended bot of the app stays: only here can it be restarted or closed. */
export function strip(sessions: readonly SessionInfo[]): StripGroup[] {
  const inBar = sessions.filter((session) => !isBot(session) || session.look !== 'ended' || session.hold === 'app').sort(byPlace)
  const inGroup = (key: StripGroupKey): SessionInfo[] => {
    const own = inBar.filter((session) => stripGroupOf(session) === key)
    return key === 'finished' || key === 'resting' ? own.sort(latestFirst) : own
  }
  return STRIP_GROUPS.map((key) => ({ key, sessions: inGroup(key) }))
    .filter((group) => group.sessions.length > 0)
}

/** The groups as they were shown, with what their bots are now, so that no face moves away under the pointer. */
export function stripHeld(shown: readonly StripGroup[], now: readonly StripGroup[]): StripGroup[] {
  const left = new Map(now.flatMap((group) => group.sessions).map((session) => [session.id, session]))
  const held = shown.map(({ key, sessions }) => {
    const kept = sessions.flatMap(({ id }) => left.get(id) ?? [])
    for (const { id } of kept) left.delete(id)
    return { key, sessions: kept }
  }).filter((group) => group.sessions.length > 0)
  const last = held.at(-1)
  if (!last) return [...now]
  last.sessions.push(...left.values())
  return held
}

export interface StripFacts {
  /** Null when the pointer has never moved in the bar. */
  pointerMovedAt: number | null
  hasFocus: boolean
  /** The menu of a bot that was opened from the bar. */
  isMenuOpen: boolean
}

export function isStripBusy({ pointerMovedAt, hasFocus, isMenuOpen }: StripFacts, now: number): boolean {
  return hasFocus || isMenuOpen || (pointerMovedAt !== null && now - pointerMovedAt < STRIP_POINTER_RESTS_MS)
}

/** The mark of a face: of a session that is open twice, this window is the one that counts. */
export function stripMark({ id, inOtherWindow }: Pick<SessionInfo, 'id' | 'inOtherWindow'>, openId: string | null): 'here' | 'elsewhere' | null {
  if (id === openId) return 'here'
  return inOtherWindow ? 'elsewhere' : null
}
