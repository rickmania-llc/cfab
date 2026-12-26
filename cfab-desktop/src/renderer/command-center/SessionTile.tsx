// SessionTile (RD d15-command-center R4/R6). The read-only DOM mini-xterm
// tile: a REAL `Terminal` (via `tileRenderCore.ts`'s `usePassiveTerminal`,
// `disableStdin:true`, no addons -- 0 WebGL contexts), the fixed-viewport
// CSS scale-to-fit (Decision 2), the hover role-flip (full-rate on hover,
// same DOM terminal, no re-init), the metadata region (D:8's `StatusBadge`
// session variants + `EntityChip`, uptime, D:6's rendered LastActivityLine,
// the waiting prompt excerpt + `[Jump]`), and the visual states
// (running/waiting/idle/zoomed/exited). A click anywhere on the tile (or
// its `[Jump]`) zooms it (R5, via the `onZoom` callback the caller wires to
// `commandCenterStore.zoomSession`); the footer's action buttons never do.
import { useEffect, useRef, useState } from 'react'
import { ExternalLink, Skull } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import { StatusBadge, EntityChip } from '../components/shared'
import { attachmentToEntityRef } from '../terminal/attachmentToEntityRef'
import { sessionLabel } from '../terminal/sessionLabel'
import { formatDuration } from '../terminal/uptime'
import { usePassiveTerminal } from './tileRenderCore'
import './command-center.css'

/** `EntityChip`'s `onOpenEntity` binding (RD R4 Notes): W2 has no center-document host to open a tab in (it is a plain tree, not Dockview -- Decision 4), so the chip renders inert here rather than reaching across a window/renderer boundary D:15 owns no IPC channel for (D:15 adds no IPC channels). Sanctioned degrade, per the RD's own "or leave inert in W2 where no document host exists" escape hatch. */
function noopOpenEntity(): void {
  // Intentionally inert in W2 -- see doc comment above.
}

export interface SessionTileProps {
  session: SessionInfo
  /** IntersectionObserver visibility (R3, owned by `TileGrid`) -- offscreen suspends the D:6 attach without disposing the DOM `Terminal`. */
  isVisible: boolean
  /** This session is the currently ZOOMED one elsewhere (R5) -- the tile shows a placeholder card instead of its own terminal (its passive attach is suspended so `ZoomedSessionView` can promote to interactive). */
  isZoomed: boolean
  /** The `session:state.meta.promptExcerpt` last observed for this session while waiting-for-input (R4/R6, plan pin 4) -- `SessionInfo` itself carries no excerpt field; the caller (`TileGrid`) caches it from the `session:state` push. */
  promptExcerpt?: string
  /** `Date.now()` of this session's last observed `session:state` transition (idle-duration suffix, mirrors `agents/SessionRow`'s own convention) -- `undefined` until the first one this window has seen. */
  stateSince?: number
  now: number
  onZoom: (id: string) => void
  /** Footer Pop out -- opens (or focuses) the session's pop-out window; the tile keeps its passive preview. */
  onPopOut: (id: string) => void
  /** Footer Kill -- the caller (`TileGrid`) owns the one confirm dialog. */
  onKillRequest: (session: SessionInfo) => void
  /** Exited-only footer Close -- a real main-process remove, wired by `TileGrid`. */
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

  // Measures the tile's own allotted box (R3: "the grid reflows
  // responsively") -- a plain ResizeObserver on the outer viewport, so the
  // CSS scale factor below recomputes on every grid reflow/window resize,
  // never a per-tile `sessions.resize` (Decision 2).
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

  // Measures the terminal's own NATURAL pixel size once xterm has rendered
  // it (Decision 2: the terminal is constructed at a fixed cols/rows and
  // never `fit()`/resized -- this runs strictly after `usePassiveTerminal`'s
  // own effect has called `terminal.open(...)`, since React fires effects
  // in declaration order within one commit, so the `.xterm` node already
  // exists here).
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
