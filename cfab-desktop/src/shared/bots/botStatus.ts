// The one place that decides how a bot looks and whether it needs the user.

import type { BotJob, BotLook, BotNeed, SessionHold } from '../ipc'
import { NEW_FOR_MS, QUIET_AFTER_MS, UNEXPECTED_FOR_MS } from '../sessionLimits'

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
  /** A shell has no turns, so it never finishes one. */
  isShell?: boolean
  ended: { at: string; how: 'ended' | 'unexpected'; cause: string } | null
}

/** What the app knows besides: the stops and ends the user has dealt with, and whether it saw the bot work. */
export interface KnownOfBot {
  seen?: string
  dismissed?: string
  /** The stop at which the user put it to rest. */
  rested?: string
  /** Stops up to this time are from before the app knew finished bots. */
  restedUntil?: number
  worked?: boolean
  /** Helper agents run in it, so it only waits for them. */
  hasHelpers?: boolean
  /** How the run stands that it drives. */
  run?: 'paused' | 'running'
  /** Its run or its index failed, by a name for this failure. */
  failure?: string
}

export interface BotStatus {
  look: BotLook
  need: BotNeed | null
  since: number
}

/** Whether the user talks with it, so that its questions and stops are his to look at. */
export function worksWithYou(job: BotJob | null): boolean {
  return job === 'planner' || job === 'review'
}

function isUndismissedEnd(facts: StatusFacts, known: KnownOfBot): boolean {
  const { ended } = facts
  return ended !== null && facts.hold !== 'app' && ended.how === 'unexpected' && ended.cause !== 'gone' && ended.at !== known.dismissed
}

function hasWorked(facts: StatusFacts, known: KnownOfBot): boolean {
  return known.worked === true || Date.parse(facts.since) - facts.startedAt > NEW_FOR_MS
}

/** The need an unseen stop has once it is old enough to count, or null for a bot that simply rests. */
function needOfStop(facts: StatusFacts, known: KnownOfBot): 'quiet' | 'stopped-turn' | 'run-stopped' | null {
  if (facts.state !== 'idle' || facts.since === known.seen || known.hasHelpers) return null
  if (facts.source === 'screen') return 'quiet'
  if (facts.source === 'none') return null
  if (known.run === 'running') return 'run-stopped'
  return worksWithYou(facts.job) && hasWorked(facts, known) ? 'stopped-turn' : null
}

/** Whether the bot is at a stop that its user would have to look at now or, for a guess, a little later. */
export function isUnseenStop(facts: StatusFacts, known: KnownOfBot): boolean {
  return facts.hold !== 'none' && facts.ended === null && needOfStop(facts, known) !== null
}

function isGuess(facts: StatusFacts): boolean {
  return facts.source === 'screen' || facts.source === 'app'
}

/** A failure that nobody has put away. What the bot asks or does now goes first. */
export function isOpenFailure(facts: StatusFacts, known: KnownOfBot): boolean {
  return known.failure !== undefined && known.failure !== known.dismissed && facts.ended === null && facts.hold !== 'none' &&
    facts.state === 'idle' && !known.hasHelpers && hasWorked(facts, known)
}

/** What it did last waits for the user to put it aside. */
function isFinished(facts: StatusFacts, known: KnownOfBot): boolean {
  return !facts.isShell && facts.state === 'idle' && facts.source !== 'none' && hasWorked(facts, known) && facts.since !== known.rested &&
    Date.parse(facts.since) > (known.restedUntil ?? 0)
}

export function botStatus(facts: StatusFacts, known: KnownOfBot, now: number): BotStatus {
  const since = Date.parse(facts.ended?.at ?? facts.since) || 0
  if (facts.ended) {
    const needsUser = isUndismissedEnd(facts, known) && now - since <= UNEXPECTED_FOR_MS
    return needsUser ? { look: 'stopped', need: 'stopped-unexpectedly', since } : { look: 'ended', need: null, since }
  }
  if (facts.hold === 'none') return { look: 'not-connected', need: null, since }
  const isWorking = facts.state === 'working' || (facts.state === 'idle' && known.hasHelpers === true)
  if (known.run === 'paused' && !isWorking) return { look: 'waiting', need: 'run-paused', since }
  if (facts.state === 'waiting') return { look: 'waiting', need: facts.kind ?? 'question', since }
  if (isWorking) return { look: 'working', need: null, since }
  if (isOpenFailure(facts, known)) return { look: 'waiting', need: 'run-failed', since }
  const need = needOfStop(facts, known)
  if (need && (!isGuess(facts) || now - since >= QUIET_AFTER_MS)) return { look: 'waiting', need, since }
  return { look: need === null && isFinished(facts, known) ? 'finished' : 'resting', need: null, since }
}

/** When time alone will change the answer of `botStatus`, or null. */
export function nextStatusChange(facts: StatusFacts, known: KnownOfBot, now: number): number | null {
  const since = Date.parse(facts.ended?.at ?? facts.since) || 0
  let next: number | null = null
  if (facts.ended) next = isUndismissedEnd(facts, known) ? since + UNEXPECTED_FOR_MS + 1 : null
  else if (facts.hold !== 'none' && isGuess(facts) && needOfStop(facts, known)) next = since + QUIET_AFTER_MS
  return next !== null && next > now ? next : null
}

/** It has nothing to do, whether or not the user has put it aside. */
export function isAtRest({ look }: { look: BotLook }): boolean {
  return look === 'finished' || look === 'resting'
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
  const isReachable = look === 'working' || look === 'waiting' || isAtRest({ look })
  return { isOpenable: isReachable, isEndable: isReachable, isTickable: look === 'resting' }
}

/** Where a click on the face of a bot leads. What the app held itself still has its last picture. */
export function placeOfClick({ look }: { look: BotLook }): 'open' | 'crew' {
  return look === 'not-connected' || look === 'stopped' ? 'crew' : 'open'
}
