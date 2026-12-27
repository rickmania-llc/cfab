// A tile for every session, those that need the user first.
import { useEffect, useRef, useState } from 'react'
import { MonitorPlay } from 'lucide-react'
import { EmptyState } from '../components/shared'
import { needYouFirst } from '../../shared/bots/crew'
import { useSessions } from '../bots/botsStore'
import { useKillSessionConfirm } from '../terminal/useKillSessionConfirm'
import { useNowTick } from '../terminal/uptime'
import { useCommandCenterStore } from './commandCenterStore'
import { SessionTile } from './SessionTile'
import './command-center.css'

export function TileGrid() {
  const sessions = useSessions()
  const now = useNowTick()

  const zoomedSessionId = useCommandCenterStore((state) => state.zoomedSessionId)
  const zoomSession = useCommandCenterStore((state) => state.zoomSession)
  // The grid owns the one kill dialog for every tile (the navigator's list-owns-dialog pattern).
  const { requestKill, dialog: killDialog } = useKillSessionConfirm()

  const [visibleIds, setVisibleIds] = useState<ReadonlySet<string>>(new Set())
  const observerRef = useRef<IntersectionObserver | null>(null)

  // A tile that scrolls offscreen detaches from its session. The pty keeps running, and attaching again replays
  // the scrollback.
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

  /** One stable ref callback for every cell (the id is in `data-session-id`); React 19 runs the returned cleanup. */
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

  // Exited sessions stay in the grid until Close removes them.
  const tiles = needYouFirst(sessions)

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
