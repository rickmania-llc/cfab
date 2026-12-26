// useFactoryWebSocket keeps one run's factoryStore entry current over its watcher topic. The topic
// carries no payload, so every coalesced event re-reads the whole snapshot and diffs it against the
// last one, dispatching the store's named actions for whatever changed. The subscription is held past
// a terminal status, so an open monitor keeps showing reruns, evidence and sign-offs as they land.
import { useEffect, useRef } from 'react'
import { createTopicSubscription } from '../hooks/topicSubscription'
import type { QueryInvalidationClient } from '../hooks/queryInvalidationClient'
import type { RunStateSnapshot } from '../../shared/types/factory'
import { useFactoryStore } from './factoryStore'
import * as factoryApi from './factoryApi'
import { toastCliError } from '../components/shared'
import { isTerminal as isTerminalStatus } from '../../shared/runStatus'

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

function isTerminal(status: string | undefined): boolean {
  return status !== undefined && isTerminalStatus(status)
}

function requirementsEqual(
  a: RunStateSnapshot['requirements'],
  b: RunStateSnapshot['requirements']
): boolean {
  if (a.length !== b.length) return false
  return a.every((req, index) => req.id === b[index]?.id && req.status === b[index]?.status)
}

export interface UseFactoryWebSocketResult {
  cancel: () => void
  isConnected: boolean
}

export function useFactoryWebSocket(runId: string | null): UseFactoryWebSocketResult {
  const isConnected = useFactoryStore((state) => (runId ? state.runs[runId]?.ws_connected ?? false : false))
  // The last-known snapshot, for diffing (not itself rendered -- a plain ref,
  // never a re-render trigger of its own).
  const lastSnapshotRef = useRef<RunStateSnapshot | null>(null)

  // A failed cancel is toasted like a failed cleanup, not only logged.
  function cancel(): void {
    if (!runId) return
    factoryApi.cancelRun(runId).catch((err: unknown) => {
      toastCliError({ message: toMessage(err) })
    })
  }

  useEffect(() => {
    if (!runId) return undefined
    // Captured non-null for use in the nested `reconcile` closure below --
    // mirrors the port SOURCE's own identical fix ("Capture runId as
    // non-null for use in nested closures"); TS control-flow narrowing does
    // not persist a hook-parameter's null-check into a nested function.
    const currentRunId: string = runId

    lastSnapshotRef.current = null
    let disposed = false
    let disposeSubscription: (() => void) | null = null

    async function reconcile(isInitial: boolean): Promise<void> {
      let snapshot: RunStateSnapshot | null
      try {
        snapshot = await factoryApi.getRun(currentRunId)
      } catch (err) {
        if (disposed) return
        useFactoryStore.getState().onRunError(currentRunId, {
          message: err instanceof Error ? err.message : 'Failed to read run state'
        })
        return
      }
      if (disposed) return
      // A run dir can vanish at any read once the subscription outlives the run, as a cleanup does.
      if (!snapshot) {
        const store = useFactoryStore.getState()
        store.onRunMissing(currentRunId)
        store.removeRun(currentRunId)
        lastSnapshotRef.current = null
        return
      }

      const store = useFactoryStore.getState()
      const previous = lastSnapshotRef.current

      if (isInitial || !previous) {
        store.onRunConnected(snapshot)
      } else {
        if (previous.phase !== snapshot.phase) {
          store.onPhaseChanged(currentRunId, snapshot.phase)
        }
        if (
          previous.requirements_completed !== snapshot.requirements_completed ||
          previous.requirements_total !== snapshot.requirements_total ||
          previous.current_requirement_id !== snapshot.current_requirement_id ||
          !requirementsEqual(previous.requirements, snapshot.requirements)
        ) {
          store.onRequirementUpdated(currentRunId, {
            requirements: snapshot.requirements,
            requirements_completed: snapshot.requirements_completed,
            requirements_total: snapshot.requirements_total,
            current_requirement_id: snapshot.current_requirement_id
          })
        }
        if (previous.status !== snapshot.status && isTerminal(snapshot.status)) {
          store.onRunCompleted(currentRunId, snapshot)
        } else {
          // A non-terminal-transition re-read still needs the rest of the
          // snapshot's fields (cost/elapsed/has_*/qc_status/phase_timings/
          // source/...) refreshed absolute -- `onRunConnected` does exactly
          // that full absolute-set, but would wrongly wipe `log`/`error` if
          // called again here, so merge the snapshot fields directly.
          useFactoryStore.setState((state) => {
            const run = state.runs[currentRunId]
            if (!run) return state
            return {
              runs: { ...state.runs, [currentRunId]: { ...run, ...snapshot, last_seq: run.last_seq + 1 } }
            }
          })
        }
      }

      lastSnapshotRef.current = snapshot

      if (isTerminal(snapshot.status)) store.clearRunError(currentRunId)
    }

    void reconcile(true).then(() => {
      if (disposed) return

      const reconcileClient: QueryInvalidationClient = {
        invalidateQueries: () => void reconcile(false)
      }
      const subscription = createTopicSubscription(
        `factory/runs/${currentRunId}/*`,
        window.cfab.watch,
        window.cfab.events,
        { holdAfterTerminal: true },
        reconcileClient
      )
      disposeSubscription = () => subscription.dispose()
    })

    return () => {
      disposed = true
      disposeSubscription?.()
      useFactoryStore.getState().setWsConnected(currentRunId, false)
    }
  }, [runId])

  return { cancel, isConnected }
}
