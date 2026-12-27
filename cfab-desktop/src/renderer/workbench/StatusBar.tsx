// The bottom status bar. Each slot falls back to a neutral state when its data source is unavailable.
import { useEffect, useRef, useState } from 'react'
import { CircleDot, Loader2, Play, RefreshCw } from 'lucide-react'
import type { WatcherStatus } from '../../shared/types/topics'
import { createTopicSubscription } from '../hooks/topicSubscription'
import { useWorkbenchStore } from './workbenchStore'
import { switchUniverse } from './universeStore'
import BranchIndicator from './BranchIndicator'
import { NotificationBell } from '../ambient/NotificationBell'
import VersionLabel from './VersionLabel'
import { toastWatcherWarning } from '../components/shared'

/**
 * Phases that start the spinner (`CliInvoker` sends 'start', `BranchWatcher` 'branch-switching'); any other ends it.
 * Entries are keyed by `opId` so overlapping operations do not clear each other; the branch watcher sends none.
 */
const CLI_PROGRESS_START_PHASES = new Set(['start', 'branch-switching'])

function useCliProgress(): { active: boolean; message: string | undefined } {
  const [active, setActive] = useState<Record<string, string | undefined>>({})

  useEffect(() => {
    return window.cfab.events.on('cli:progress', (payload) => {
      const key = payload.opId ?? 'branch-switch'
      setActive((prev) => {
        if (CLI_PROGRESS_START_PHASES.has(payload.phase)) return { ...prev, [key]: payload.message }
        return Object.fromEntries(Object.entries(prev).filter(([entryKey]) => entryKey !== key))
      })
    })
  }, [])

  const keys = Object.keys(active)
  return { active: keys.length > 0, message: keys.length > 0 ? active[keys[keys.length - 1]] : undefined }
}

const WATCHER_POLL_MS = 8000

/** Polls, as watcher health has no push event. Toasts when it leaves `ok`, not on a first read that is already bad. */
function useWatcherHealth(): { status: WatcherStatus | null; refresh: () => void } {
  const [status, setStatus] = useState<WatcherStatus | null>(null)
  const previousHealthRef = useRef<WatcherStatus['health'] | null>(null)

  function poll(): void {
    void window.cfab.watch
      .status()
      .then((next) => {
        if (previousHealthRef.current === 'ok' && next.health !== 'ok') {
          toastWatcherWarning(next)
        }
        previousHealthRef.current = next.health
        setStatus(next)
      })
      .catch(() => setStatus(null))
  }

  useEffect(() => {
    poll()
    const interval = setInterval(poll, WATCHER_POLL_MS)
    return () => clearInterval(interval)
  }, [])

  function refresh(): void {
    void window.cfab.watch.refresh().finally(poll)
  }

  return { status, refresh }
}

/** Sessions that have not exited; null if the list call fails. */
function useSessionCount(): number | null {
  const [count, setCount] = useState<number | null>(null)

  useEffect(() => {
    let cancelled = false

    async function refresh(): Promise<void> {
      try {
        const sessions = await window.cfab.sessions.list()
        if (cancelled) return
        setCount(sessions.filter((session) => session.state !== 'exited').length)
      } catch {
        if (!cancelled) setCount(null)
      }
    }

    void refresh()
    const unlistenState = window.cfab.events.on('session:state', () => void refresh())
    const unlistenRemoved = window.cfab.events.on('session:removed', () => void refresh())
    return () => {
      cancelled = true
      unlistenState()
      unlistenRemoved()
    }
  }, [])

  return count
}

/** Running factory runs, re-read on each `factory/runs/*` event; null if the read fails. */
function useActiveRunCount(): number | null {
  const [count, setCount] = useState<number | null>(null)

  useEffect(() => {
    let cancelled = false

    async function refresh(): Promise<void> {
      try {
        const { runs } = await window.cfab.store.getRuns({ status: 'running' })
        if (!cancelled) setCount(runs.length)
      } catch {
        if (!cancelled) setCount(null)
      }
    }

    void refresh()
    const subscription = createTopicSubscription('factory/runs/*', window.cfab.watch, window.cfab.events, {}, {
      invalidateQueries: () => void refresh()
    })
    return () => {
      cancelled = true
      subscription.dispose()
    }
  }, [])

  return count
}

function watcherHealthLabel(status: WatcherStatus | null): string {
  if (!status) return 'watchers unknown'
  if (status.health === 'ok') return 'watchers ✓'
  if (status.health === 'degraded') return `watchers degraded${status.message ? `: ${status.message}` : ''}`
  return 'watchers unavailable'
}

function watcherHealthColor(status: WatcherStatus | null): string {
  if (!status) return 'var(--cfab-status-neutral)'
  if (status.health === 'ok') return 'var(--cfab-status-success)'
  if (status.health === 'degraded') return 'var(--cfab-status-warning)'
  return 'var(--cfab-status-neutral)'
}

export function StatusBar() {
  const api = useWorkbenchStore((state) => state.dockviewApi)
  const { status: watcherStatus, refresh: refreshWatcher } = useWatcherHealth()
  const sessionCount = useSessionCount()
  const activeRunCount = useActiveRunCount()
  const cliProgress = useCliProgress()

  function goToUniverse(universe: 'agents' | 'factory'): void {
    if (!api) return
    switchUniverse(api, universe)
  }

  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        height: 24,
        padding: '0 8px',
        fontSize: '0.75rem',
        color: 'var(--cfab-foreground)',
        background: 'var(--cfab-card)',
        borderTop: '1px solid var(--cfab-border)'
      }}
    >
      <BranchIndicator />
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        {cliProgress.active && (
          <span
            style={{ display: 'flex', alignItems: 'center', gap: 4 }}
            title={cliProgress.message ?? 'Running a CLI operation…'}
          >
            <Loader2 size={12} className="cfab-spin" />
            {cliProgress.message ?? 'Working…'}
          </span>
        )}
        <span style={{ display: 'flex', alignItems: 'center', gap: 4 }} title={watcherHealthLabel(watcherStatus)}>
          <CircleDot size={12} color={watcherHealthColor(watcherStatus)} />
          {watcherHealthLabel(watcherStatus)}
          {watcherStatus?.health !== 'ok' && (
            <button
              type="button"
              title="Refresh watcher status"
              aria-label="Refresh watcher status"
              onClick={refreshWatcher}
              style={{ background: 'transparent', border: 'none', color: 'inherit', cursor: 'pointer', display: 'flex' }}
            >
              <RefreshCw size={12} />
            </button>
          )}
        </span>
        <button
          type="button"
          onClick={() => goToUniverse('agents')}
          title="Go to Agents"
          style={{ background: 'transparent', border: 'none', color: 'inherit', cursor: 'pointer' }}
        >
          {sessionCount === null ? 'sessions --' : `${sessionCount} session${sessionCount === 1 ? '' : 's'}`}
        </button>
        <button
          type="button"
          onClick={() => goToUniverse('factory')}
          title="Go to Factory"
          style={{
            background: 'transparent',
            border: 'none',
            color: 'inherit',
            cursor: 'pointer',
            display: 'flex',
            alignItems: 'center',
            gap: 4
          }}
        >
          <Play size={12} />
          {activeRunCount === null ? 'runs --' : `${activeRunCount} run${activeRunCount === 1 ? '' : 's'}`}
        </button>
        <VersionLabel />
        <NotificationBell />
      </div>
    </div>
  )
}

export default StatusBar
