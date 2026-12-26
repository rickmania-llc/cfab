// useTerminalSessions / useKillTerminalSession (RD d9-terminal-dock R6; the
// frozen hook re-backed onto `sessions.*`). Re-implements
// `hooks/useTerminal.ts`'s exported hook NAMES
// (`cfab-ui/frontend/src/hooks/useTerminal.ts`, re-implemented, never
// imported -- Port-Source Facts) against `sessions.list()` + `session:state`
// push instead of the port's `useQuery(..., refetchInterval: 5000)` --
// **the 5s poll is dropped** (ui-port-inventory grail's own callout).
import { useCallback, useEffect, useState } from 'react'
import type { SessionInfo } from '../../shared/ipc'

export interface TerminalSessionsResult {
  sessions: SessionInfo[]
  isLoading: boolean
  error: Error | null
}

function toError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err))
}

/**
 * `useTerminalSessions()` -- every known session (`sessions.list()`),
 * re-fetched on every `session:state` and `session:removed` push (no
 * poll). Sorted stably:
 * waiting-for-input first (component-catalog §7.1 / ui-port Rec 2), then
 * by spawn time -- a FIXED field, never uptime/last-activity itself, so
 * rows don't jitter on every tick the way sorting by a continuously
 * changing duration would (RD R6 Notes: "so rows don't jitter on every
 * `session:state` tick").
 */
export function useTerminalSessions(): TerminalSessionsResult {
  const [sessions, setSessions] = useState<SessionInfo[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<Error | null>(null)

  useEffect(() => {
    let cancelled = false

    async function refresh(): Promise<void> {
      try {
        const list = await window.cfab.sessions.list()
        if (cancelled) return
        setSessions(sortSessions(list))
        setError(null)
      } catch (err) {
        if (!cancelled) setError(toError(err))
      } finally {
        if (!cancelled) setIsLoading(false)
      }
    }

    void refresh()
    const unlistenState = window.cfab.events.on('session:state', () => void refresh())
    const unlistenLaunchState = window.cfab.events.on('session:launch-state', () => void refresh())
    const unlistenRemoved = window.cfab.events.on('session:removed', () => void refresh())
    return () => {
      cancelled = true
      unlistenState()
      unlistenLaunchState()
      unlistenRemoved()
    }
  }, [])

  return { sessions, isLoading, error }
}

function sortSessions(sessions: readonly SessionInfo[]): SessionInfo[] {
  return [...sessions].sort((a, b) => {
    const aWaiting = a.state === 'waiting-for-input' ? 0 : 1
    const bWaiting = b.state === 'waiting-for-input' ? 0 : 1
    if (aWaiting !== bWaiting) return aWaiting - bWaiting
    return a.spawnedAt - b.spawnedAt
  })
}

export interface KillTerminalSessionResult {
  kill: (id: string) => Promise<void>
  isPending: boolean
  error: Error | null
}

/** `useKillTerminalSession()` -- `sessions.kill(id)` (behind the caller's own ConfirmDialog). No cache to invalidate here: main removes the record as part of the kill and `useTerminalSessions` drops the id on the resulting `session:removed` push. */
export function useKillTerminalSession(): KillTerminalSessionResult {
  const [isPending, setIsPending] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const kill = useCallback(async (id: string): Promise<void> => {
    setIsPending(true)
    setError(null)
    try {
      await window.cfab.sessions.kill(id)
    } catch (err) {
      setError(toError(err))
      throw err
    } finally {
      setIsPending(false)
    }
  }, [])

  return { kill, isPending, error }
}
