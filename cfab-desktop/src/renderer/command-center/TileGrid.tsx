// A tile for every session, those waiting for input first.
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

/** `SessionInfo` has neither the prompt excerpt nor the time of the last state change; `session:state` does. */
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
