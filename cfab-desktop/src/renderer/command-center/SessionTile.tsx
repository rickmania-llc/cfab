// A read-only preview of one session: a real xterm at a fixed size, scaled with CSS to fit the tile. A click zooms it;
// the footer buttons do not.
import { useEffect, useRef, useState } from 'react'
import { ExternalLink, Square } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import { NOT_CONNECTED } from '../../shared/bots/botText'
import { BotFace } from '../bots/BotFace'
import { StatusBadge, EntityChip } from '../components/shared'
import { attachmentToEntityRef } from '../terminal/attachmentToEntityRef'
import { formatDuration } from '../terminal/uptime'
import { usePassiveTerminal } from './tileRenderCore'
import './command-center.css'

/** This window has no document tabs to open an entity in, so its chips do nothing. */
function noopOpenEntity(): void {
}

export interface SessionTileProps {
  session: SessionInfo
  /** Whether the tile is in sight. */
  isVisible: boolean
  /** The session has a bigger view over the grid, so its tile shows a short note. */
  isZoomed: boolean
  now: number
  onZoom: (id: string) => void
  /** Opens or focuses the session's pop-out window; the tile keeps its preview. */
  onPopOut: (id: string) => void
  /** The grid owns the confirm dialog. */
  onEndRequest: (session: SessionInfo) => void
  /** Removes an exited session. */
  onClose: (id: string) => void
}

export function SessionTile(props: SessionTileProps) {
  if (!props.isZoomed) return <LiveTile {...props} />
  return (
    <div className="cfab-cc-tile cfab-cc-tile--zoomed-placeholder">
      <span className="cfab-cc-tile__zoomed-label">{props.session.name} -- zoomed</span>
    </div>
  )
}

function LiveTile({
  session,
  isVisible,
  now,
  onZoom,
  onPopOut,
  onEndRequest,
  onClose
}: SessionTileProps) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const naturalWrapRef = useRef<HTMLDivElement>(null)
  const [tileSize, setTileSize] = useState<{ width: number; height: number } | null>(null)
  const [naturalSize, setNaturalSize] = useState<{ width: number; height: number } | null>(null)

  const isExited = session.state === 'exited'
  const isWaiting = session.state === 'waiting-for-input'
  const isUnreachable = session.hold === 'none'

  usePassiveTerminal(naturalWrapRef, {
    sessionId: session.id,
    isHeld: session.hold === 'helper',
    startedAt: session.spawnedAt,
    isShown: isVisible && !isExited && !isUnreachable,
    isPageShown: true
  })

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
  }, [session.id, session.spawnedAt])

  const scale =
    naturalSize && tileSize && naturalSize.width > 0 && naturalSize.height > 0
      ? Math.min(tileSize.width / naturalSize.width, tileSize.height / naturalSize.height)
      : 1

  function handleZoom(): void {
    if (isExited || isUnreachable) return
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
    session.state === 'idle' || session.state === 'waiting-for-input'
      ? ` · ${session.state === 'idle' ? 'idle' : 'waiting'} ${formatDuration(session.since, now)}`
      : ''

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
      aria-label={`${session.name} -- ${isExited ? 'exited' : 'click to zoom in'}`}
      onClick={handleZoom}
      onKeyDown={handleKeyDown}
    >
      <div ref={viewportRef} className="cfab-cc-tile__viewport">
        <div
          ref={naturalWrapRef}
          className="cfab-cc-tile__terminal-natural"
          style={{ transform: `scale(${scale})` }}
        />
        {isUnreachable && (
          <div className="cfab-cc-tile__elsewhere">
            <BotFace job={session.job} look={session.look} need={session.need} size={68} />
            <p>{NOT_CONNECTED}</p>
          </div>
        )}
      </div>

      <div className="cfab-cc-tile__meta">
        <div className="cfab-cc-tile__badge-row">
          <StatusBadge status={session.look} showIcon />
          {isWaiting && !isUnreachable && (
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
              disabled={isExited || isUnreachable}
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
              title={`End ${session.name}`}
              aria-label={`End ${session.name}`}
              disabled={isExited || isUnreachable}
              onClick={(event) => {
                event.stopPropagation()
                onEndRequest(session)
              }}
            >
              <Square size={11} />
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
