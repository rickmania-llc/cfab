// TileGrid (RD d15-command-center R3). The responsive fan-out of every live
// session from `sessions.list()` (reusing D:9's own `useTerminalSessions`
// hook verbatim -- it already gives the waiting-first STABLE sort R3 asks
// for, secondary-sorted by spawn time, with no poll, re-fetching on every
// `session:state` push, R7 reuse discipline); the `IntersectionObserver`
// offscreen-pause (deactivate/reactivate via `tileRenderCore.ts`'s
// `active` flag -- see that module's header comment for the concrete D:6
// mapping); the new/exited-tile lifecycle.
import { useEffect, useRef, useState } from 'react'
import { MonitorPlay } from 'lucide-react'
import { EmptyState } from '../components/shared'
import type { SessionStatePayload } from '../../shared/ipc'
import { useTerminalSessions } from '../hooks/useTerminal'
import { useKillSessionConfirm } from '../terminal/useKillSessionConfirm'
import { useNowTick } from '../terminal/uptime'
import { useCommandCenterStore } from './commandCenterStore'
import { SessionTile } from './SessionTile'
import './command-center.css'

/**
 * Caches two pieces of per-session metadata `SessionInfo` itself does not
 * carry (mirrors `agents/AgentsNavigator`'s own `useStateSince` precedent,
 * R7 reuse-of-pattern): the `session:state.meta.promptExcerpt` last seen
 * while `waiting-for-input` (plan pin 4 -- R4/R6's tile excerpt line) and
 * the `Date.now()` of each session's last observed transition (the idle/
 * waiting duration suffix).
 */
function useSessionStateCache(): {
  promptExcerpts: Readonly<Record<string, string | undefined>>
  stateSince: Readonly<Record<string, number>>
} {
  const [promptExcerpts, setPromptExcerpts] = useState<Record<string, string | undefined>>({})
  const [stateSince, setStateSince] = useState<Record<string, number>>({})

  useEffect(() => {
    const unlisten = window.cfab.events.on('session:state', (payload: SessionStatePayload) => {
      setStateSince((prev) => ({ ...prev, [payload.id]: Date.now() }))
      if (payload.state === 'waiting-for-input') {
        setPromptExcerpts((prev) => ({ ...prev, [payload.id]: payload.meta?.promptExcerpt }))
      }
    })
    return unlisten
  }, [])

  return { promptExcerpts, stateSince }
}

export function TileGrid() {
  const { sessions } = useTerminalSessions()
  const { promptExcerpts, stateSince } = useSessionStateCache()
  const now = useNowTick()

  const zoomedSessionId = useCommandCenterStore((state) => state.zoomedSessionId)
  const zoomSession = useCommandCenterStore((state) => state.zoomSession)
  // The grid owns the one kill dialog for every tile (the navigator's list-owns-dialog pattern).
  const { requestKill, dialog: killDialog } = useKillSessionConfirm()

  const [visibleIds, setVisibleIds] = useState<ReadonlySet<string>>(new Set())
  const observerRef = useRef<IntersectionObserver | null>(null)

  // One shared IntersectionObserver over every tile wrapper (RD R3 / grail
  // Theme 7) -- a tile scrolling offscreen removes it from `visibleIds`,
  // which flips `SessionTile`'s `isVisible` prop to false and, via
  // `tileRenderCore.ts`'s `active` flag, suspends its D:6 attach WITHOUT
  // gating the pty (bytes keep accruing in D:6's ring; reactivation
  // replays then resumes live -- pin 8).
  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        setVisibleIds((prev) => {
          const next = new Set(prev)
          let changed = false
          for (const entry of entries) {
            const id = (entry.target as HTMLElement).dataset.sessionId
            if (!id) continue
            if (entry.isIntersecting && !next.has(id)) {
              next.add(id)
              changed = true
            } else if (!entry.isIntersecting && next.has(id)) {
              next.delete(id)
              changed = true
            }
          }
          return changed ? next : prev
        })
      },
      { threshold: 0 }
    )
    observerRef.current = observer
    return () => observer.disconnect()
  }, [])

  /**
   * A SINGLE stable ref callback, shared by every tile wrapper (the id
   * itself travels via the `data-session-id` JSX attribute below, read back
   * in the observer's own callback above -- so this function never needs
   * per-id memoization). React 19's ref-callback-returns-a-cleanup-function
   * form (used here) is what makes `unobserve` correct without any manual
   * element/id bookkeeping: React invokes the returned cleanup with the
   * SAME closed-over `el` right before detaching/replacing this ref, so
   * there is no separate "which element was this id last attached to"
   * state to track (and no ref `.current` read during render -- this
   * function's own body only ever runs at commit time, on attach/detach).
   */
  function registerTileElement(el: HTMLDivElement | null): (() => void) | void {
    if (!el) return
    const observer = observerRef.current
    observer?.observe(el)
    return () => observer?.unobserve(el)
  }

  function handleClose(id: string): void {
    void window.cfab.sessions.remove(id).catch((err: unknown) => console.error('[command-center] remove failed:', err))
  }

  // Opens directly: the tile's passive preview is unaffected by the interactive move.
  function handlePopOut(id: string): void {
    void window.cfab.windows
      .openTerminalWindow(id)
      .catch((err: unknown) => console.error('[command-center] pop-out failed:', err))
  }

  // Exited sessions stay in the grid (with the exited visual state) until
  // Close removes them from the roster itself -- there is no client-side
  // dismissed set to filter through.
  const tiles = sessions

  return (
    <>
      {tiles.length === 0 ? (
        <div className="cfab-cc-grid">
          <EmptyState
            icon={MonitorPlay}
            message="No live sessions"
            hint="Spawn one from the + New session menu above."
          />
        </div>
      ) : (
        <div className="cfab-cc-grid">
          {tiles.map((session) => (
            <div
              key={session.id}
              data-session-id={session.id}
              ref={registerTileElement}
              className="cfab-cc-grid__cell"
            >
              <SessionTile
                session={session}
                isVisible={visibleIds.has(session.id)}
                isZoomed={zoomedSessionId === session.id}
                promptExcerpt={promptExcerpts[session.id]}
                stateSince={stateSince[session.id]}
                now={now}
                onZoom={(id) => void zoomSession(id)}
                onPopOut={handlePopOut}
                onKillRequest={requestKill}
                onClose={handleClose}
              />
            </div>
          ))}
        </div>
      )}
      {killDialog}
    </>
  )
}

export default TileGrid
