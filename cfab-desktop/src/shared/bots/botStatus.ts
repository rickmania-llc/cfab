// The one place that decides how a bot looks and whether it needs the user.

import type { BotJob, BotLook, BotNeed, SessionHold } from '../ipc'

export type RecordedState = 'working' | 'waiting' | 'idle' | 'ended' | 'unknown'
export type StatusSource = 'agent' | 'screen' | 'none' | 'app'

/** What a record says, or the app of a session that it holds itself. */
export interface StatusFacts {
  hold: SessionHold
  job: BotJob | null
  state: RecordedState
  kind: 'permission' | 'question' | 'auth' | null
  source: StatusSource
  /** The time as it is written: what was seen is compared by its text. */
  since: string
  startedAt: number
  ended: { at: string; how: 'ended' | 'unexpected'; cause: string } | null
}

/** What the app knows besides: the stops and ends the user has dealt with, and whether it saw the bot work. */
export interface KnownOfBot {
  seen?: string
  dismissed?: string
  worked?: boolean
}

export interface BotStatus {
  look: BotLook
  need: BotNeed | null
  since: number
}

/** A guess needs this long a silence before it counts as a stop. */
export const QUIET_AFTER_MS = 15_000
export const NEW_FOR_MS = 30_000
export const UNEXPECTED_FOR_MS = 7 * 24 * 60 * 60 * 1000

const JOBS_THAT_ASK: (BotJob | null)[] = ['planner', 'review']

function isUndismissedEnd(facts: StatusFacts, known: KnownOfBot): boolean {
  const { ended } = facts
  return ended !== null && facts.hold !== 'app' && ended.how === 'unexpected' && ended.cause !== 'gone' && ended.at !== known.dismissed
}

function hasWorked(facts: StatusFacts, known: KnownOfBot): boolean {
  return known.worked === true || Date.parse(facts.since) - facts.startedAt > NEW_FOR_MS
}

/** The need an unseen stop has once it is old enough to count, or null for a bot that simply rests. */
function needOfStop(facts: StatusFacts, known: KnownOfBot): 'quiet' | 'stopped-turn' | null {
  if (facts.state !== 'idle' || facts.since === known.seen) return null
  if (facts.source === 'screen') return 'quiet'
  if (facts.source === 'none') return null
  return JOBS_THAT_ASK.includes(facts.job) && hasWorked(facts, known) ? 'stopped-turn' : null
}

/** Whether the bot is at a stop that its user would have to look at now or, for a guess, a little later. */
export function isUnseenStop(facts: StatusFacts, known: KnownOfBot): boolean {
  return facts.hold !== 'none' && facts.ended === null && needOfStop(facts, known) !== null
}

function isGuess(facts: StatusFacts): boolean {
  return facts.source === 'screen' || facts.source === 'app'
}

export function botStatus(facts: StatusFacts, known: KnownOfBot, now: number): BotStatus {
  const since = Date.parse(facts.ended?.at ?? facts.since) || 0
  if (facts.ended) {
    const needsUser = isUndismissedEnd(facts, known) && now - since <= UNEXPECTED_FOR_MS
    return needsUser ? { look: 'stopped', need: 'stopped-unexpectedly', since } : { look: 'ended', need: null, since }
  }
  if (facts.hold === 'none') return { look: 'not-connected', need: null, since }
  if (facts.state === 'waiting') return { look: 'waiting', need: facts.kind ?? 'question', since }
  if (facts.state === 'working') return { look: 'working', need: null, since }
  const need = needOfStop(facts, known)
  if (need && (!isGuess(facts) || now - since >= QUIET_AFTER_MS)) return { look: 'waiting', need, since }
  return { look: 'resting', need: null, since }
}

/** When time alone will change the answer of `botStatus`, or null. */
export function nextStatusChange(facts: StatusFacts, known: KnownOfBot, now: number): number | null {
  const since = Date.parse(facts.ended?.at ?? facts.since) || 0
  let next: number | null = null
  if (facts.ended) next = isUndismissedEnd(facts, known) ? since + UNEXPECTED_FOR_MS + 1 : null
  else if (facts.hold !== 'none' && isGuess(facts) && needOfStop(facts, known)) next = since + QUIET_AFTER_MS
  return next !== null && next > now ? next : null
}

export interface BotRule {
  /** Its terminal can be shown here. */
  isOpenable: boolean
  isEndable: boolean
  /** It can be chosen together with others, to end them. */
  isTickable: boolean
}

/** What can be done with a bot. Every button and menu asks here. */
export function botRule({ look }: { look: BotLook }): BotRule {
  const isReachable = look === 'working' || look === 'waiting' || look === 'resting'
  return { isOpenable: isReachable, isEndable: isReachable, isTickable: look === 'resting' }
}

/** Where a click on the face of a bot leads. What the app held itself still has its last picture in the drawer. */
export function placeOfClick({ look }: { look: BotLook }): 'drawer' | 'crew' {
  return look === 'not-connected' || look === 'stopped' ? 'crew' : 'drawer'
}
