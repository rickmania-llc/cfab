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
 * Every session, re-read on each session push. Those waiting for input come first, then by spawn time: a fixed value,
 * so rows do not jitter.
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

/** Main removes the record as part of the kill, and `useTerminalSessions` drops it on `session:removed`. */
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
