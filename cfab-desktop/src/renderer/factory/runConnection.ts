// One subscription for each run that is shown, however many views show it.
import { createTopicSubscription } from '../hooks/topicSubscription'
import type { QueryInvalidationClient } from '../hooks/queryInvalidationClient'
import type { RunStateSnapshot } from '../../shared/types/factory'
import { isTerminal } from '../../shared/runStatus'
import { countedViews } from './countedViews'
import { useFactoryStore } from './factoryStore'
import * as factoryApi from './factoryApi'

function requirementsEqual(
  a: RunStateSnapshot['requirements'],
  b: RunStateSnapshot['requirements']
): boolean {
  if (a.length !== b.length) return false
  return a.every((req, index) => req.id === b[index]?.id && req.status === b[index]?.status)
}

function connect(currentRunId: string): () => void {
  /** Kept only to diff against. */
  let last: RunStateSnapshot | null = null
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
      last = null
      return
    }

    const store = useFactoryStore.getState()
    const previous = last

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
        // Merge the other fields (cost, elapsed, QC status): `onRunConnected` would wipe `log` and `error`.
        useFactoryStore.setState((state) => {
          const run = state.runs[currentRunId]
          if (!run) return state
          return {
            runs: { ...state.runs, [currentRunId]: { ...run, ...snapshot, last_seq: run.last_seq + 1 } }
          }
        })
      }
    }

    last = snapshot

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
}

/** Keeps the run's entry in the store up to date until the view that is given back is closed. */
export const viewRun = countedViews(connect)
