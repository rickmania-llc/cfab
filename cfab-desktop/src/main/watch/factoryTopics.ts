// Factory run-state topic semantics: which topic belongs to a run, and when a run's watch is released.

export { TERMINAL_RUN_STATUSES } from '../../shared/runStatus'
import { isTerminal, type RunStatus } from '../../shared/runStatus'

export function isTerminalRunStatus(status: string): status is RunStatus {
  return isTerminal(status)
}

/**
 * Extracts `runId` from a run-scoped `factory/runs/{run}/*` topic name;
 * `null` for the coarse `factory/runs/*` root (the run list -- never
 * terminal itself) or anything else.
 */
export function runScopedTopicRunId(topic: string): string | null {
  const match = /^factory\/runs\/([^/]+)\/\*$/.exec(topic)
  return match ? match[1] : null
}

/**
 * Tracks which runs have already reached a terminal status and had their
 * run-scoped watch released (R9) -- once released, a run is never
 * re-registered (an id is never reused by a new run in practice). Pure
 * bookkeeping only; the fs read that determines a run's *current* status
 * lives in the caller (`WatcherService`, via D:3's `getRun` loader) --
 * `requirements_completed` needs no tracking here at all, since this
 * feature never accumulates it: every re-read simply reports whatever
 * absolute value is currently on disk (R2's "re-read, don't replay" rule),
 * so a re-read or a coalesced burst structurally cannot double-count, and
 * the retired WS transport's `seq`/`catch_up`/`buffer_available`
 * gap-recovery machinery has nothing to be ported in the first place --
 * `TopicEvent` (R2/R4) has no `seq` field.
 */
export class FactoryRunReleaseTracker {
  private readonly released = new Set<string>()

  isReleased(runId: string): boolean {
    return this.released.has(runId)
  }

  /**
   * Records `runId`'s current status. Returns `true` exactly once -- the
   * first time this run is observed in a terminal status, i.e. the moment
   * its watch should be released -- and `false` on every call before or
   * after that transition, so the caller never double-releases.
   */
  observe(runId: string, status: string): boolean {
    if (this.released.has(runId)) return false
    if (!isTerminalRunStatus(status)) return false
    this.released.add(runId)
    return true
  }
}
