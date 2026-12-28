// Which waits of the bots are new and which are over. A wait is a bot and the time since which it waits.
import type { BotNeed, SessionInfo } from '../../shared/ipc'

/** A turn that ended is no question, and only Crew shows it. */
const QUESTIONS: (BotNeed | null)[] = ['permission', 'question', 'auth']

/** A shell needs nobody as a bot does, but a command in it can wait for an answer. */
function isWaiting({ need, agentType, state }: SessionInfo): boolean {
  return QUESTIONS.includes(need) || (agentType === 'shell' && state === 'waiting-for-input')
}

export interface WaitsChange {
  began: SessionInfo[]
  /** The IDs of the sessions whose wait is over. */
  over: string[]
}

export class Waits {
  private open: Map<string, number> | null = null
  /** Kept after the wait: a record that cannot be read for a moment must not make the same wait a new one. */
  private readonly known = new Map<string, number>()

  /** The first list is what was there before the app, and nothing in it is new. */
  next(sessions: readonly SessionInfo[]): WaitsChange {
    const waiting = sessions.filter(isWaiting)
    const now = new Map(waiting.map(({ id, since }) => [id, since]))
    const before = this.open
    this.open = now
    const began = waiting.filter(({ id, since }) => this.known.get(id) !== since)
    for (const { id, since } of waiting) this.known.set(id, since)
    if (!before) return { began: [], over: [] }
    return { began, over: [...before].filter(([id, since]) => now.get(id) !== since).map(([id]) => id) }
  }
}
