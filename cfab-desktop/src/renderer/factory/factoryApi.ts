// The factory's store reads and CLI writes for the renderer; a refused write throws a CliCommandError.
import type { CliResult } from '../../shared/types/cli'
import type { FactoryRunListResponse, RunsFilter, RunStateSnapshot } from '../../shared/types/factory'
import type { ReadArtifactResult } from '../../shared/ipc'
import { unwrapCliResult } from '../cliError'

function unwrap(result: CliResult, verb: string): void {
  unwrapCliResult(result, verb)
}

export function getRuns(filter?: RunsFilter): Promise<FactoryRunListResponse> {
  return window.cfab.store.getRuns(filter)
}

export function getRun(runId: string): Promise<RunStateSnapshot | null> {
  return window.cfab.store.getRun(runId)
}

export function readArtifact(path: string): Promise<ReadArtifactResult> {
  return window.cfab.store.readArtifact(path)
}

// The run mutations need no manual invalidation: each CLI write fires the run's watcher topic.
export function cancelRun(runId: string): Promise<void> {
  return window.cfab.cli.mutate('run cancel', { runId }).then((result) => unwrap(result, 'run cancel'))
}

export const CLEANUP_CONFIRM_MESSAGE =
  "Deletes the run's data and its worktree, even if the run hasn't been reviewed or is still running. " +
  'Uncommitted changes in the worktree are lost; the dev branch and the planning-store reports are kept. ' +
  'This cannot be undone.'

// The desktop's confirmation dialog is the user's say-so, so it overrides the CLI's review gate.
export function cleanupRun(runId: string): Promise<void> {
  return window.cfab.cli
    .mutate('run cleanup', { runId, force: true })
    .then((result) => unwrap(result, 'run cleanup'))
}
