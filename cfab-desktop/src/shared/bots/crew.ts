// Groups, orders and counts of bots, the same on every screen.

import type { SessionInfo } from '../ipc'

export interface BotCounts {
  bots: number
  needYou: number
}

export function isBot(session: Pick<SessionInfo, 'agentType'>): boolean {
  return session.agentType !== 'shell'
}

export function countBots(sessions: Pick<SessionInfo, 'agentType' | 'look' | 'need'>[]): BotCounts {
  const bots = sessions.filter((session) => isBot(session) && session.look !== 'ended')
  return { bots: bots.length, needYou: bots.filter((bot) => bot.need !== null).length }
}
