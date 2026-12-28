// The cards of bots that stopped unexpectedly: what brought several of them down at once is told once.

import type { SessionInfo } from '../ipc'
import { stoppedReason } from './botText'

/** Counted from one end to the next: after a restart they are written when somebody first looks. */
const TOGETHER_MS = 2 * 60 * 1000

export interface StoppedCard {
  key: string
  title: string
  reason: string
  bots: SessionInfo[]
}

const endOf = ({ ended, since }: SessionInfo): number => ended?.at ?? since

function cardOf(bots: SessionInfo[], reason: string): StoppedCard {
  return {
    key: bots[0].id,
    title: bots.length > 1 ? `${bots.length} bots stopped unexpectedly` : bots[0].name,
    reason,
    bots
  }
}

/** One card for each chain of ends with the same reason. */
export function stoppedTogether(sessions: readonly SessionInfo[]): StoppedCard[] {
  const stopped = sessions.filter(({ need }) => need === 'stopped-unexpectedly').sort((one, other) => endOf(one) - endOf(other))
  const chains: { reason: string; bots: SessionInfo[] }[] = []
  for (const bot of stopped) {
    const reason = stoppedReason(bot)
    const chain = chains.filter((each) => each.reason === reason).at(-1)
    const last = chain?.bots.at(-1)
    if (chain && last && endOf(bot) - endOf(last) <= TOGETHER_MS) chain.bots.push(bot)
    else chains.push({ reason, bots: [bot] })
  }
  return chains.map(({ bots, reason }) => cardOf(bots, reason))
}

/** What stands under Needs you: the shared cards first, then each other bot in the order given. */
export function cardsThatNeedYou(bots: readonly SessionInfo[]): (StoppedCard | SessionInfo)[] {
  const shared = stoppedTogether(bots).filter((card) => card.bots.length > 1)
  const inCards = new Set(shared.flatMap((card) => card.bots.map(({ id }) => id)))
  return [...shared, ...bots.filter(({ id }) => !inCards.has(id))]
}
