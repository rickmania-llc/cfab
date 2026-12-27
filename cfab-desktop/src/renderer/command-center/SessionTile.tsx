// A read-only preview of one session: a real xterm at a fixed size, scaled with CSS to fit the tile. A click zooms it;
// the footer buttons do not.
import { useEffect, useRef, useState } from 'react'
import { ExternalLink, Skull } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import { StatusBadge, EntityChip } from '../components/shared'
import { attachmentToEntityRef } from '../terminal/attachmentToEntityRef'
import { sessionLabel } from '../terminal/sessionLabel'
import { formatDuration } from '../terminal/uptime'
import { usePassiveTerminal } from './tileRenderCore'
import './command-center.css'

/** This window has no document tabs to open an entity in, so its chips do nothing. */
function noopOpenEntity(): void {
}

export interface SessionTileProps {
  session: SessionInfo
  /** Offscreen tiles detach from their session but keep their terminal. */
  isVisible: boolean
  /** While zoomed, the tile shows a placeholder and detaches, so that the zoomed view can attach. */
  isZoomed: boolean
  /** `SessionInfo` has no excerpt, so the grid keeps the one from `session:state`. */
  promptExcerpt?: string
  /** When the state last changed; undefined until this window has seen a change. */
  stateSince?: number
  now: number
  onZoom: (id: string) => void
  /** Opens or focuses the session's pop-out window; the tile keeps its preview. */
  onPopOut: (id: string) => void
  /** The grid owns the confirm dialog. */
  onKillRequest: (session: SessionInfo) => void
  /** Removes an exited session. */
  onClose: (id: string) => void
}

export function SessionTile({
  session,
  isVisible,
  isZoomed,
  promptExcerpt,
  stateSince,
  now,
  onZoom,
  onPopOut,
  onKillRequest,
  onClose
}: SessionTileProps) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const naturalWrapRef = useRef<HTMLDivElement>(null)
  const [tileSize, setTileSize] = useState<{ width: number; height: number } | null>(null)
  const [naturalSize, setNaturalSize] = useState<{ width: number; height: number } | null>(null)

  const isExited = session.state === 'exited'
  const isWaiting = session.state === 'waiting-for-input'
  const active = isVisible && !isZoomed && !isExited

  const handle = usePassiveTerminal(naturalWrapRef, { sessionId: session.id, active })

  // A reflow of the grid changes the CSS scale only; the session is never resized.
  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport) return
    const ro = new ResizeObserver((entries) => {
      const box = entries[0]?.contentRect
      if (box) setTileSize({ width: box.width, height: box.height })
    })
    ro.observe(viewport)
    return () => ro.disconnect()
  }, [])

  // The terminal's natural size. `.xterm` exists by now because the effect that opens the terminal is declared, and so
  // runs, before this one.
  useEffect(() => {
    const wrap = naturalWrapRef.current
    const el = wrap?.querySelector<HTMLElement>('.xterm')
    if (!el) return
    const ro = new ResizeObserver((entries) => {
      const box = entries[0]?.contentRect
      if (box && box.width > 0 && box.height > 0) setNaturalSize({ width: box.width, height: box.height })
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [session.id, isZoomed])

  const scale =
    naturalSize && tileSize && naturalSize.width > 0 && naturalSize.height > 0
      ? Math.min(tileSize.width / naturalSize.width, tileSize.height / naturalSize.height)
      : 1

  function handleZoom(): void {
    if (isExited) return
    onZoom(session.id)
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLDivElement>): void {
    // A key event bubbling up from a footer button must not also zoom the tile.
    if (event.target !== event.currentTarget) return
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      handleZoom()
    }
  }

  const entityRef = attachmentToEntityRef(session.attachment)
  const idleDurationSuffix =
    (session.state === 'idle' || session.state === 'waiting-for-input') && stateSince !== undefined
      ? ` · ${session.state === 'idle' ? 'idle' : 'waiting'} ${formatDuration(stateSince, now)}`
      : ''

  if (isZoomed) {
    return (
      <div className="cfab-cc-tile cfab-cc-tile--zoomed-placeholder">
        <span className="cfab-cc-tile__zoomed-label">{sessionLabel(session)} -- zoomed</span>
      </div>
    )
  }

  return (
    <div
      className={
        'cfab-cc-tile' +
        (isWaiting ? ' cfab-cc-tile--waiting' : '') +
        (session.state === 'idle' ? ' cfab-cc-tile--idle' : '') +
        (isExited ? ' cfab-cc-tile--exited' : '')
      }
      role="button"
      tabIndex={0}
      aria-label={`${sessionLabel(session)} -- ${isExited ? 'exited' : 'click to zoom in'}`}
      onClick={handleZoom}
      onKeyDown={handleKeyDown}
      onMouseEnter={() => handle.setFastCadence(true)}
      onMouseLeave={() => handle.setFastCadence(false)}
    >
      <div ref={viewportRef} className="cfab-cc-tile__viewport">
        <div
          ref={naturalWrapRef}
          className="cfab-cc-tile__terminal-natural"
          style={{ transform: `scale(${scale})` }}
        />
      </div>

      <div className="cfab-cc-tile__meta">
        <div className="cfab-cc-tile__badge-row">
          <StatusBadge status={session.state} showIcon />
          {isWaiting && (
            <button
              type="button"
              className="cfab-cc-tile__jump"
              onClick={(event) => {
                event.stopPropagation()
                onZoom(session.id)
              }}
            >
              [Jump]
            </button>
          )}
        </div>

        {entityRef && (
          <div className="cfab-cc-tile__chips">
            <EntityChip target={entityRef} onOpenEntity={noopOpenEntity} />
          </div>
        )}

        {isWaiting && promptExcerpt && <div className="cfab-cc-tile__excerpt">{promptExcerpt}</div>}

        <div className="cfab-cc-tile__activity" title={session.lastActivity}>
          {session.lastActivity}
        </div>

        <div className="cfab-cc-tile__footer">
          <span>
            {formatDuration(session.spawnedAt, now)}
            {idleDurationSuffix}
          </span>
          <div className="cfab-cc-tile__actions">
            <button
              type="button"
              className="cfab-cc-tile__action"
              title="Pop out terminal"
              aria-label="Pop out terminal"
              disabled={isExited}
              onClick={(event) => {
                event.stopPropagation()
                onPopOut(session.id)
              }}
            >
              <ExternalLink size={12} />
            </button>
            <button
              type="button"
              className="cfab-cc-tile__action"
              title="Kill session"
              aria-label="Kill session"
              disabled={isExited}
              onClick={(event) => {
                event.stopPropagation()
                onKillRequest(session)
              }}
            >
              <Skull size={12} />
            </button>
            {isExited && (
              <button
                type="button"
                className="cfab-cc-tile__close"
                onClick={(event) => {
                  event.stopPropagation()
                  onClose(session.id)
                }}
              >
                Close
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

export default SessionTile
