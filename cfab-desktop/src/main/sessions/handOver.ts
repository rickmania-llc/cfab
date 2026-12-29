// Ends a bot once another one that took its work over runs. Nothing here starts a bot.

import type { EndResult, SessionInfo } from '../../shared/ipc'
import { isInTheMiddle } from '../../shared/bots/crew'
import { NEW_BOT_NEVER_RAN, keptRunningText } from '../../shared/bots/botText'
import type { Clock } from './held/clock'
import { REOPEN_PROVES_MS, START_LOOK_EVERY_MS, START_WAIT_MS } from './held/limits'

export interface HandOverDeps {
  clock: Clock
  /** Whether a bot runs now, and whether its agent has said something itself. */
  lifeOf: (id: string) => { isLive: boolean; hasReported: boolean }
  /** The bot as it is now, read anew. */
  look: (id: string) => Promise<SessionInfo | undefined>
  end: (id: string) => Promise<EndResult[]>
}

/** Resolves with null, or with why the old bot was left as it is. */
export async function handOver(deps: HandOverDeps, oldId: string, newId: string): Promise<string | null> {
  if (oldId === newId || !(await isProved(deps, newId))) return NEW_BOT_NEVER_RAN
  const old = await deps.look(oldId)
  if (!old || old.look === 'ended' || old.look === 'stopped') return null
  if (isInTheMiddle(old)) return keptRunningText(old)
  const [result] = await deps.end(oldId)
  return result?.reason ?? null
}

/** An agent that cannot start has a record for a moment too, so it has to live for a while or to say something. */
async function isProved({ clock, lifeOf }: HandOverDeps, id: string): Promise<boolean> {
  const until = clock.now() + START_WAIT_MS
  let since: number | null = null
  while (clock.now() < until) {
    const { isLive, hasReported } = lifeOf(id)
    if (isLive) {
      since ??= clock.now()
      if (hasReported || clock.now() - since >= REOPEN_PROVES_MS) return true
    } else if (since !== null) return false
    await new Promise<void>((resolve) => void clock.after(START_LOOK_EVERY_MS, resolve))
  }
  return false
}
