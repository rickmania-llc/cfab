// What quitting means for the sessions, and the one state for both ways out: the app's own quit and the close of its
// last window, each of which sets off the other.
import { quitNotice, whatEnds } from '../shared/bots/botText'
import type { QuitRequestedPayload, SessionInfo } from '../shared/ipc'
import { QUIT_LIST_WAIT_MS, QUIT_QUESTION_COUNTS_MS, QUIT_START_WAIT_MS } from '../shared/sessionLimits'
import type { Clock } from './sessions/held/clock'

export type QuitPlan = { kind: 'go'; notice: { title: string; body: string } | null } | { kind: 'ask'; question: QuitRequestedPayload }

export function quitPlan(sessions: readonly SessionInfo[]): QuitPlan {
  const running = sessions.filter(({ state, look }) => state !== 'exited' && look !== 'ended' && look !== 'stopped')
  const ending = running.filter(({ hold }) => hold === 'app')
  const staying = running.filter(({ hold }) => hold === 'helper').length
  if (ending.length === 0) return { kind: 'go', notice: staying > 0 ? quitNotice(staying) : null }
  return { kind: 'ask', question: { ending: ending.map((session) => ({ id: session.id, name: session.name, what: whatEnds(session), job: session.job })), staying } }
}

export interface QuittingDeps {
  clock: Clock
  sessions: () => Promise<readonly SessionInfo[]>
  /** What is known at once, for when the list does not come. */
  lastKnown: () => readonly SessionInfo[]
  /** Resolves when it is known of every start what became of it. */
  startsDecided: () => Promise<void>
  /** Puts the question in the role window that is there; false when there is none. */
  ask: (question: QuitRequestedPayload) => boolean
  /** Only starts the notice, which has to get there without the app. */
  notify: (notice: { title: string; body: string }) => void
  /** Ends what the app holds. */
  endOwn: () => Promise<void>
  quit: () => void
}

export class Quitting {
  private readonly deps: QuittingDeps
  private isDeciding = false
  private isLeaving = false
  private askedAt: number | null = null

  constructor(deps: QuittingDeps) {
    this.deps = deps
  }

  /** The app wants to quit. True holds it back, and the app quits again by itself or after the answer. */
  quitAsked(): boolean {
    if (this.isLeaving) return false
    if (!this.isDeciding && !this.isAsked()) {
      this.isDeciding = true
      void this.decide()
    }
    return true
  }

  /** A role window wants to close. True holds it back. */
  windowCloses(isLast: boolean): boolean {
    return isLast && this.quitAsked()
  }

  async confirmed(): Promise<void> {
    await this.deps.endOwn().catch((error: unknown) => console.error('[quit] not everything could be ended:', error))
    this.leave()
  }

  cancelled(): void {
    this.askedAt = null
  }

  private isAsked(): boolean {
    return this.askedAt !== null && this.deps.clock.now() - this.askedAt < QUIT_QUESTION_COUNTS_MS
  }

  /** Whatever fails here, the app must not become one that nobody can close. */
  private async decide(): Promise<void> {
    try {
      await this.atMost(QUIT_START_WAIT_MS, this.deps.startsDecided(), () => undefined)
      const plan = quitPlan(await this.atMost(QUIT_LIST_WAIT_MS, this.deps.sessions(), this.deps.lastKnown))
      if (plan.kind === 'ask') {
        if (!this.deps.ask(plan.question)) return await this.confirmed()
        this.askedAt = this.deps.clock.now()
        return
      }
      if (plan.notice) this.tell(plan.notice)
      this.leave()
    } catch (error) {
      console.error('[quit] asking about the sessions failed:', error)
      await this.confirmed()
    } finally {
      this.isDeciding = false
    }
  }

  private leave(): void {
    this.isLeaving = true
    this.deps.quit()
  }

  private tell(notice: { title: string; body: string }): void {
    try {
      this.deps.notify(notice)
    } catch (error) {
      console.error('[quit] the notice could not be started:', error)
    }
  }

  /** What *wait* gives, or *instead* when it fails or is late. */
  private atMost<T>(ms: number, wait: Promise<T>, instead: () => T): Promise<T> {
    return new Promise((resolve, reject) => {
      const giveUp = (): void => {
        try {
          resolve(instead())
        } catch (error) {
          reject(error instanceof Error ? error : new Error(String(error)))
        }
      }
      const stop = this.deps.clock.after(ms, giveUp)
      wait.finally(stop).then(resolve, giveUp)
    })
  }
}
