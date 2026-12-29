// Which alert a change of a bot raises. It is decided here and nowhere else.

import type { NotificationNavigatePayload, SessionInfo } from '../ipc'
import { isTerminal } from '../runStatus'
import { ALERT_WAITS_MS } from '../sessionLimits'
import { cardOf } from './botCard'
import { worksWithYou } from './botStatus'

export type AlertKind =
  | 'permission' | 'question' | 'auth' | 'stopped-turn' | 'run-paused' | 'run-stopped' | 'run-failed'
  | 'finished' | 'shell' | 'stopped-unexpectedly'

/** Something about a bot that is worth an alert, by a name that stays the same while it is the same. */
export interface AlertReason {
  kind: AlertKind
  key: string
}

/** What is known of the user and one bot. */
export interface Attendance {
  /** He is at it now. */
  isAt: boolean
  /** When he was last there or dealt with it, or null. */
  last: number | null
  /** Its helper has not said yet whether somebody is there. */
  isUnsure?: boolean
}

export interface AlertMemory {
  /** Every reason that was there once: one that is away for a moment is not new when it comes back. */
  known: ReadonlySet<string>
  /** When the user was last alerted for it. */
  alertedAt: number | null
}

export const NOTHING_KNOWN: AlertMemory = { known: new Set(), alertedAt: null }

/** Which requests a bot has open; a helper without request IDs only says since when it waits. */
function openRequests({ requests, need, since }: SessionInfo, kind: 'permission' | 'question'): AlertReason[] {
  const found = requests.filter((request) => request.kind === kind)
  if (found.length > 0) return found.map(({ id }) => ({ kind, key: `${kind} ${id}` }))
  return need === kind ? [{ kind, key: `${kind} since ${since}` }] : []
}

function finishOf({ run, finished }: SessionInfo): AlertReason[] {
  const isFinished = run && isTerminal(run.status) && run.status !== 'failed'
  return [
    ...(isFinished ? [{ kind: 'finished', key: finishKey(run.id) } as const] : []),
    ...(finished ? [{ kind: 'finished', key: finished } as const] : [])
  ]
}

export function finishKey(runId: string): string {
  return `run ${runId} finished`
}

export function failureKey(runId: string): string {
  return `run ${runId} failed`
}

export function pauseKey(runId: string, pausedAt: string | null): string {
  return `run ${runId} paused ${pausedAt ?? ''}`
}

function needsOfRun({ need, since, run }: SessionInfo): AlertReason[] {
  switch (need) {
    case 'auth': return [{ kind: need, key: `${need} since ${since}` }]
    case 'run-paused': return [{ kind: need, key: pauseKey(run?.id ?? '', run?.pausedAt ?? null) }]
    case 'run-stopped': return [{ kind: need, key: `${need} since ${since}` }]
    case 'run-failed': return [{ kind: need, key: run?.status === 'failed' ? failureKey(run.id) : `index failed since ${since}` }]
    default: return []
  }
}

/** A bot stops in the moment in which its run is done, and the run may be read a little later. */
export function whenSure({ need, since }: Pick<SessionInfo, 'need' | 'since'>, time: number): number | null {
  const at = since + ALERT_WAITS_MS
  return need === 'run-stopped' && time < at ? at : null
}

/** Everything about the bot as it is now that can be alerted. A bot that only went quiet has nothing. */
export function reasonsOf(bot: SessionInfo, time: number): AlertReason[] {
  const { agentType, state, need, since, job } = bot
  if (agentType === 'shell') return state === 'waiting-for-input' ? [{ kind: 'shell', key: `shell since ${since}` }] : []
  const permissions = openRequests(bot, 'permission')
  if (!worksWithYou(job)) return [...permissions, ...openRequests(bot, 'question'), ...(whenSure(bot, time) === null ? needsOfRun(bot) : []), ...finishOf(bot)]
  const calls = need === 'question' || need === 'auth' || need === 'stopped-turn'
  return calls ? [...permissions, { kind: need, key: `${need} since ${since}` }] : permissions
}

/** A wait stays the same one when its request is told later than the wait, or is not told while its helper is away. */
function withoutRenamed(before: SessionInfo | null, now: SessionInfo, reasons: AlertReason[], known: ReadonlySet<string>): AlertReason[] {
  return reasons.filter(({ kind }, at) => {
    const isFirst = reasons.findIndex((other) => other.kind === kind) === at
    if (!isFirst || before?.need !== kind || now.need !== kind || before.since !== now.since) return true
    const hadNames = before.requests.some((request) => request.kind === kind)
    const hasNames = now.requests.some((request) => request.kind === kind)
    return hadNames === hasNames || (hasNames && !known.has(`${kind} since ${now.since}`))
  })
}

/** The alerts that this change raises, and what to remember of it. */
export function alertFor(before: SessionInfo | null, now: SessionInfo, at: Attendance, memory: AlertMemory, time: number): { raised: AlertReason[]; memory: AlertMemory } {
  const reasons = reasonsOf(now, time)
  const fresh = withoutRenamed(before, now, reasons.filter(({ key }) => !memory.known.has(key)), memory.known)
  const known = new Set([...memory.known, ...reasons.map(({ key }) => key)])
  const wasThere = memory.alertedAt === null || (at.last !== null && at.last > memory.alertedAt)
  const isOneCall = now.agentType !== 'shell' && worksWithYou(now.job)
  const raised = fresh.filter(({ kind }) => kind === 'shell' || (!at.isAt && (kind === 'permission' || !isOneCall || wasThere)))
  return { raised, memory: { known, alertedAt: raised.length > 0 ? time : memory.alertedAt } }
}

/** Where the user can help it on. */
export function targetOf(bot: SessionInfo, { kind, key }: AlertReason): NotificationNavigatePayload {
  if (kind === 'stopped-unexpectedly') return { bots: { view: 'crew', id: bot.id } }
  const asked = bot.requests.find((request) => key === `${request.kind} ${request.id}`)
  const canReply = kind === 'run-paused' && (cardOf(bot)?.replies.length ?? 0) > 0
  const isOnCard = canReply || (asked?.canAnswer === true && !worksWithYou(bot.job))
  return isOnCard ? { bots: { view: 'crew', id: bot.id } } : { sessionRef: bot.id }
}
