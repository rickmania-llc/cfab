// The factory read hooks over the store, each bound to its watcher topic, plus the cancel and cleanup
// mutations and the Cancel/Cleanup guard the run row and header share.
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTopic } from '../hooks/useTopic'
import { registerQuery } from '../hooks/queryRegistry'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { createReadGuard } from '../../shared/readGuard'
import type { QueryKey } from '../../shared/topicBindings'
import type { FactoryRunListResponse, RunsFilter, RunStateSnapshot } from '../../shared/types/factory'
import * as factoryApi from './factoryApi'
import { useFactoryStore } from './factoryStore'
import { isPaused } from '../../shared/runStatus'

export interface FactoryQueryResult<T> {
  data: T | undefined
  isLoading: boolean
  error: Error | null
  refetch: () => void
}

function toError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err))
}

/** Fetches on mount and on each key change, and again when the key is invalidated. */
export function useFactoryQuery<T>(
  queryKey: QueryKey,
  fetcher: () => Promise<T>,
  options?: { enabled?: boolean }
): FactoryQueryResult<T> {
  const enabled = options?.enabled ?? true
  const [data, setData] = useState<T>()
  const [isLoading, setIsLoading] = useState(enabled)
  const [error, setError] = useState<Error | null>(null)
  const [readGuard] = useState(createReadGuard)

  const fetcherRef = useRef(fetcher)
  // eslint-disable-next-line react-hooks/refs
  fetcherRef.current = fetcher

  const keySignature = queryKey.join(' ')

  const refetch = useCallback(() => {
    if (!enabled) return
    const shouldShow = readGuard.start(keySignature)
    setIsLoading(true)
    fetcherRef.current().then(
      (result) => {
        if (!shouldShow()) return
        setData(result)
        setError(null)
        setIsLoading(false)
      },
      (err: unknown) => {
        if (!shouldShow()) return
        setError(toError(err))
        setIsLoading(false)
      }
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, keySignature])

  useEffect(() => {
    /* eslint-disable-next-line react-hooks/set-state-in-effect */
    refetch()
  }, [refetch])

  useEffect(() => {
    if (!enabled) return undefined
    return registerQuery(queryKey, refetch)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refetch, enabled, keySignature])

  return { data, isLoading, error, refetch }
}

export function useFactoryRuns(filter?: RunsFilter): FactoryQueryResult<FactoryRunListResponse> {
  const result = useFactoryQuery(['factory', 'runs'], () => factoryApi.getRuns(filter))
  useTopic('factory/runs/*')
  return result
}

export function useFactoryRun(runId: string): FactoryQueryResult<RunStateSnapshot | null> {
  const enabled = Boolean(runId)
  const result = useFactoryQuery(['factory', 'runs', runId], () => factoryApi.getRun(runId), { enabled })
  useTopic(`factory/runs/${runId}/*`, { enabled, holdAfterTerminal: true })
  return result
}

// The store holds the branch only while the run's monitor is open; otherwise one read, as the branch never changes.
export function useRunBranch(runId: string | undefined): string | undefined {
  const storeBranch = useFactoryStore((state) => (runId ? state.runs[runId]?.dev_branch : undefined))
  const [readBranch, setReadBranch] = useState<{ runId: string; branch: string | undefined }>()

  useEffect(() => {
    if (!runId || storeBranch) return undefined
    let cancelled = false
    factoryApi
      .getRun(runId)
      .then((run) => {
        if (!cancelled) setReadBranch({ runId, branch: run?.dev_branch })
      })
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [runId, storeBranch])

  return storeBranch ?? (readBranch && readBranch.runId === runId ? readBranch.branch : undefined)
}

export function useFactoryRunningCount(): number {
  const { data } = useFactoryRuns()
  return data?.runs.filter((run) => run.status === 'running').length ?? 0
}

// The cancel and cleanup hooks need no manual invalidation: each CLI write fires the run's watcher topic.

export interface UseFactoryMutationResult {
  isPending: boolean
  error: Error | null
}

export interface UseCancelFactoryRunResult extends UseFactoryMutationResult {
  cancelRun: (runId: string) => Promise<void>
}

export function useCancelFactoryRun(): UseCancelFactoryRunResult {
  const [isPending, setIsPending] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const cancelRun = useCallback(async (runId: string): Promise<void> => {
    setIsPending(true)
    setError(null)
    try {
      await factoryApi.cancelRun(runId)
    } catch (err) {
      const wrapped = toError(err)
      setError(wrapped)
      throw wrapped
    } finally {
      setIsPending(false)
    }
  }, [])

  return { cancelRun, isPending, error }
}

export interface UseCleanupFactoryRunResult extends UseFactoryMutationResult {
  cleanupRun: (runId: string) => Promise<void>
}

export function useCleanupFactoryRun(): UseCleanupFactoryRunResult {
  const [isPending, setIsPending] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const cleanupRun = useCallback(async (runId: string): Promise<void> => {
    setIsPending(true)
    setError(null)
    try {
      await factoryApi.cleanupRun(runId)
      // The open monitor shows the cleaned-up message rather than waiting for a read that never comes.
      const store = useFactoryStore.getState()
      if (store.selectedRunId === runId) store.setSelectedRunId(null)
      store.onRunMissing(runId)
      store.removeRun(runId)
    } catch (err) {
      const wrapped = toError(err)
      setError(wrapped)
      throw wrapped
    } finally {
      setIsPending(false)
    }
  }, [])

  return { cleanupRun, isPending, error }
}

// One Cancel and Cleanup guard shared by the run row's menu and the run header.
export const CLI_DISABLED_TOOLTIP = 'Cannot signal CLI process — use Ctrl-C in terminal'
const D1_PENDING_TOOLTIP_PREFIX = 'Requires CLI run verbs — coming soon'

export interface RunLifecycleSubject {
  run_id: string
  status: string
  source?: string
  testing_pause?: unknown
}

function pausedCancelTooltip(runId: string): string {
  return `Reply \`cancel\` in the waiting session (or run \`/cfab-factory resume ${runId}\` and reply \`cancel\`)`
}

export interface RunLifecycleGating {
  canCancel: boolean
  cancelTooltip?: string
  canCleanup: boolean
  cleanupTooltip?: string
  isCancelPending: boolean
  isCleanupPending: boolean
  handleCancel: () => Promise<void>
  handleCleanup: () => Promise<void>
}

export function useRunLifecycleGating(run: RunLifecycleSubject): RunLifecycleGating {
  const { capabilities } = useCliCapabilities()
  const { cancelRun, isPending: isCancelPending } = useCancelFactoryRun()
  const { cleanupRun, isPending: isCleanupPending } = useCleanupFactoryRun()

  const cancelAvailable = capabilities?.['run cancel']?.available ?? false
  const cleanupAvailable = capabilities?.['run cleanup']?.available ?? false
  const isCliSourced = run.source === 'cli'

  // A CLI-launched run can never be signalled from here, so that reason outranks a missing verb.
  const cliTooltip = isPaused(run) ? pausedCancelTooltip(run.run_id) : CLI_DISABLED_TOOLTIP
  const cancelTooltip = isCliSourced ? cliTooltip : cancelAvailable ? undefined : D1_PENDING_TOOLTIP_PREFIX

  return {
    canCancel: cancelAvailable && !isCliSourced,
    cancelTooltip,
    canCleanup: cleanupAvailable,
    cleanupTooltip: cleanupAvailable ? undefined : D1_PENDING_TOOLTIP_PREFIX,
    isCancelPending,
    isCleanupPending,
    handleCancel: () => cancelRun(run.run_id),
    handleCleanup: () => cleanupRun(run.run_id)
  }
}

// A live run ticks locally, since the watcher only fires on writes; a terminal or paused run shows the loader's value.
export function useLiveElapsedMs(
  status: string,
  startedAt: string | undefined,
  elapsedMs: number,
  paused = false
): number {
  const isLive = (status === 'running' || status === 'pending') && !paused
  const started = startedAt ? Date.parse(startedAt) : Number.NaN
  const canTick = isLive && !Number.isNaN(started)

  // The clock is read only in the effect, so render stays pure; `elapsedMs` seeds the first frame.
  const [liveMs, setLiveMs] = useState(elapsedMs)

  useEffect(() => {
    if (!canTick) return undefined
    const update = () => setLiveMs(Math.max(0, Date.now() - started))
    update()
    const interval = setInterval(update, 1000)
    return () => clearInterval(interval)
  }, [canTick, started])

  return canTick ? liveMs : elapsedMs
}
