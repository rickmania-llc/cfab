// Groups, orders and counts of bots, the same on every screen.

import type { SessionInfo } from '../ipc'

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

/** Those that need the user, then the others, each in the order of the strip. */
export function needYouFirst<Session extends Pick<SessionInfo, 'need' | 'place' | 'id'>>(sessions: readonly Session[]): Session[] {
  return [...sessions].sort((one, other) => Number(one.need === null) - Number(other.need === null) || byPlace(one, other))
}

export function countBots(sessions: readonly Pick<SessionInfo, 'agentType' | 'look' | 'need'>[]): BotCounts {
  const bots = sessions.filter((session) => isBot(session) && session.look !== 'ended')
  return { bots: bots.length, needYou: bots.filter((bot) => bot.need !== null).length }
}
