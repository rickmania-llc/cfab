// Keeps one run's factoryStore entry current. The watcher topic carries no payload, so every event re-reads the
// snapshot and diffs it against the last. The subscription is held past a terminal status, so an open monitor
// still shows reruns, evidence and sign-offs as they land.
import { useEffect } from 'react'
import { useFactoryStore } from './factoryStore'
import * as factoryApi from './factoryApi'
import { viewRun } from './runConnection'
import { toastCliError } from '../components/shared'

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export interface UseFactoryWebSocketResult {
  cancel: () => void
  isConnected: boolean
}

export function useFactoryWebSocket(runId: string | null): UseFactoryWebSocketResult {
  const isConnected = useFactoryStore((state) => (runId ? state.runs[runId]?.ws_connected ?? false : false))

  // A failed cancel is toasted like a failed cleanup, not only logged.
  function cancel(): void {
    if (!runId) return
    factoryApi.cancelRun(runId).catch((err: unknown) => {
      toastCliError({ message: toMessage(err) })
    })
  }

  useEffect(() => (runId ? viewRun(runId) : undefined), [runId])

  return { cancel, isConnected }
}
