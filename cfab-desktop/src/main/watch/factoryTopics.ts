// Factory run-state topic semantics: which topic belongs to a run, and when a run's watch is released.

export { TERMINAL_RUN_STATUSES } from '../../shared/runStatus'
import { isTerminal, type RunStatus } from '../../shared/runStatus'

export function isTerminalRunStatus(status: string): status is RunStatus {
  return isTerminal(status)
}

/** `null` for anything that is not one run's topic, including the run list `factory/runs/*`. */
export function runScopedTopicRunId(topic: string): string | null {
  const match = /^factory\/runs\/([^/]+)\/\*$/.exec(topic)
  return match ? match[1] : null
}

/** Run ids are not reused, so a released run is remembered for good. */
export class FactoryRunReleaseTracker {
  private readonly released = new Set<string>()

  isReleased(runId: string): boolean {
    return this.released.has(runId)
  }

  /** True only the first time the run is seen finished, so it is never released twice. */
  observe(runId: string, status: string): boolean {
    if (this.released.has(runId)) return false
    if (!isTerminalRunStatus(status)) return false
    this.released.add(runId)
    return true
  }
}
