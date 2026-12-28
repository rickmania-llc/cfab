// What quitting means for the sessions, and the one state for both ways out: the app's own quit and the close of its
// last window, each of which sets off the other.
import { quitNotice, whatEnds } from '../shared/bots/botText'
import type { QuitRequestedPayload, SessionInfo } from '../shared/ipc'
import type { Clock } from './sessions/held/clock'

export type QuitPlan = { kind: 'go'; notice: { title: string; body: string } | null } | { kind: 'ask'; question: QuitRequestedPayload }

export function quitPlan(sessions: readonly SessionInfo[]): QuitPlan {
  const running = sessions.filter(({ state, look }) => state !== 'exited' && look !== 'ended' && look !== 'stopped')
  const ending = running.filter(({ hold }) => hold === 'app')
  const staying = running.filter(({ hold }) => hold === 'helper').length
  if (ending.length === 0) return { kind: 'go', notice: staying > 0 ? quitNotice(staying) : null }
  return { kind: 'ask', question: { ending: ending.map((session) => ({ id: session.id, name: session.name, what: whatEnds(session), job: session.job })), staying } }
}

const START_WAIT_MS = 2000
const NOTICE_WAIT_MS = 1000
/** An older question is sent again: a page that was loaded anew has lost it, and the app could not be closed. */
const QUESTION_COUNTS_MS = 2000

export interface QuittingDeps {
  clock: Clock
  sessions: () => Promise<readonly SessionInfo[]>
  /** Resolves when it is known of every start what became of it. */
  startsDecided: () => Promise<void>
  /** Puts the question in the role window that is there; false when there is none. */
  ask: (question: QuitRequestedPayload) => boolean
  /** Resolves when the system shows it. */
  notify: (notice: { title: string; body: string }) => Promise<void>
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
    return this.askedAt !== null && this.deps.clock.now() - this.askedAt < QUESTION_COUNTS_MS
  }

  /** Whatever fails here, the app must not become one that nobody can close. */
  private async decide(): Promise<void> {
    try {
      await this.atMost(START_WAIT_MS, this.deps.startsDecided())
      const plan = quitPlan(await this.deps.sessions())
      if (plan.kind === 'ask') {
        if (!this.deps.ask(plan.question)) return await this.confirmed()
        this.askedAt = this.deps.clock.now()
        return
      }
      if (plan.notice) await this.atMost(NOTICE_WAIT_MS, this.deps.notify(plan.notice))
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

  private atMost(ms: number, wait: Promise<void>): Promise<void> {
    return new Promise((resolve) => {
      const stop = this.deps.clock.after(ms, resolve)
      void wait.catch(() => {}).then(() => {
        stop()
        resolve()
      })
    })
  }
}
