// The StatusBar (RD d7-workbench-shell R8, component-catalog 2.4;
// panel-catalog §3). A ~24px full-width bottom strip. Left cluster:
// BranchIndicator. Right cluster: WatcherHealth, SessionCount,
// ActiveRunCount, NotificationBell (D:14 mounts its real popover content
// into this slot -- see `NotificationBell.tsx`'s own doc comment for the
// resolved injection mechanism). Markup-self-sufficient (plain chrome
// elements, no D:8 primitive). Every right-cluster slot degrades
// gracefully to a neutral/zero-unknown state when its owning feed (D:4/D:6)
// is absent, per the RD's own "every feed must degrade gracefully" rule.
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
 * The `cli:progress` seam's renderer consumer (R-I6, d16-desktop-punch-
 * list) -- previously emitted by two producers (`CliInvoker`'s
 * `onProgress` for a long-running mutation, `BranchWatcher`'s `onProgress`
 * for a detected branch switch, both via `cliHandlers.ts`'s
 * `broadcastCliProgress`/`WatcherService`'s own broadcast) with NO
 * subscriber anywhere in the renderer. A branch-switch/long-CLI-op spinner
 * here closes the loop. Keyed by `opId ?? 'branch-switch'` (the
 * branch-watcher's own emission carries no `opId`, per `CliProgressPayload`'s
 * doc comment) so overlapping in-flight ops don't clear each other's
 * spinner early; the STATUS BAR shows one spinner + the most recently
 * started op's message, which is enough for "something long-running is
 * happening" -- this app has no per-op progress UI to route to instead.
 */
/**
 * The `cli:progress` phases that MEAN "a long op just started -- show the
 * spinner", across BOTH producers of this seam. `CliInvoker.mutate` emits
 * `'start'` (d5-cli-invoker R9); `BranchWatcher` emits `'branch-switching'`
 * for a file-watch-detected out-of-band branch switch (d4-watcher-topics
 * R3, `branchWatcher.ts:143`). Any other phase (`'end'`, `'error'`,
 * `'branch-switch-done'`) is terminal and clears the keyed entry.
 *
 * R-I6 fix (d16-desktop-punch-list triage): the original consumer treated
 * only the literal `'start'` phase as "show", so the branchWatcher path --
 * whose start phase is `'branch-switching'`, NOT `'start'` -- hit the
 * removal branch and its spinner could never render, leaving the documented
 * branch-switch behavior dead. Keying the show-set explicitly restores it
 * without touching either producer's phase vocabulary.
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

/**
 * WatcherHealth (R8): `watch.status()` has no dedicated push event, so this
 * polls -- plus an immediate re-check after the manual-refresh affordance's
 * own `watch.refresh()` call. `null` (neutral/unknown) whenever D:4 is
 * absent or the call rejects.
 *
 * R-I4 (d16-desktop-punch-list): wires `toastWatcherWarning` to the
 * observable degraded TRANSITION this polling loop already surfaces --
 * fires once when health flips from `'ok'` to `'degraded'`/`'manifest-
 * absent'`, never on the initial poll (an app that STARTS degraded is not
 * a new event worth interrupting the user for) and never again while it
 * stays degraded (no toast spam every 8s).
 */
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

/** SessionCount (R8): total non-`exited` sessions, from D:6's `sessions.list()`, re-fetched on `session:state` and `session:removed`. `null` (neutral/unknown) whenever D:6 is absent. */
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

/** ActiveRunCount (R8): count of `status:'running'` factory runs (store-derived). Refetches on the `factory/runs/*` topic (D:4) via the same subscription core `useTopic` itself uses. `null` (neutral/unknown) whenever the initial fetch rejects. */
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

  /** D:17 R1/R3: the SessionCount/ActiveRunCount click-throughs are universe switches now -- the same single `switchUniverse` path the rail itself drives, so a click-through restores that universe's own center tab set too. */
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
