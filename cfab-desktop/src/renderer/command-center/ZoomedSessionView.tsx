// ZoomedSessionView (RD d15-command-center R5). Promote-to-interactive:
// clicking a tile expands it to a full interactive terminal in place, over
// the grid. R7 reuse discipline -- this is EXACTLY a D:9-style interactive
// terminal (the RD's own words), so it reuses D:9's `TerminalView` DIRECTLY
// (construct/write core, input->`sessions.write`, the ACK loop, resize
// ownership via `sessions.resize(id, cols, rows)`, and the WebGL
// attach-on-visible/dispose-on-hidden policy, `webglPolicy.ts`) rather than
// re-deriving any of that transport -- `TerminalView`'s own `isVisible` prop
// IS this feature's zoom-in/zoom-out trigger (Decision 1): mounted only
// while zoomed, so `isVisible` is always `true` for its lifetime and its
// cleanup effect (unmount, on zoom-out) calls `webglPolicy.dispose()`
// unconditionally -- attach-on-zoom-in / dispose-on-zoom-out on exactly the
// isolated one-`loadAddon`/one-`dispose` seam Decision 1 asks for, without
// this feature owning a second WebGL policy. `TerminalView`'s own mount
// effect calls `sessions.attach(sessionId, 'interactive')` -- by the time
// this component mounts, `commandCenterStore.zoomSession` has already
// awaited `sessions.detach(sessionId)` (releasing the tile's passive slot),
// so this attach is a REAL promotion, never a same-webContents no-op (see
// `commandCenterStore.ts`'s header comment).
import { useEffect } from 'react'
import { ExternalLink, Skull } from 'lucide-react'
import TerminalView from '../terminal/TerminalView'
import { useTerminalSessions } from '../hooks/useTerminal'
import { sessionLabel } from '../terminal/sessionLabel'
import { useKillSessionConfirm } from '../terminal/useKillSessionConfirm'
import { useCommandCenterStore } from './commandCenterStore'
import './command-center.css'
import { isAgentLaunchModalActive } from '../terminal/modalActive'
import { LaunchConfigurationDetails } from '../terminal/LaunchConfigurationDetails'

export function ZoomedSessionView() {
  const zoomedSessionId = useCommandCenterStore((state) => state.zoomedSessionId)
  const closeZoom = useCommandCenterStore((state) => state.closeZoom)
  const { sessions } = useTerminalSessions()
  const {
    requestKill,
    dialog: killDialog,
    isOpen: killDialogOpen,
    dismiss: dismissKill
  } = useKillSessionConfirm({ onKilled: () => void closeZoom() })

  // Esc fans back to the grid (R5) -- click-out is the overlay's own
  // backdrop `onClick` below (stopped from the terminal body so a click
  // INSIDE the terminal never closes it).
  //
  // Registered in the CAPTURE phase: after zoom-to-interact the xterm's helper
  // textarea has focus and would otherwise swallow Escape (sending `\x1b` to
  // the pty and stopping propagation), so a bubble-phase document listener
  // never fired -- the advertised "Esc ✕" shortcut was dead in the common
  // case. Capturing Escape at `document` lets us close BEFORE it reaches the
  // terminal, then `preventDefault`/`stopPropagation` keeps xterm from also
  // seeing it. Scoped to THIS zoom overlay only -- the workbench terminal dock
  // (W1, `TerminalView` used directly) is untouched and still delivers Esc to
  // its pty, so full terminal use lives there.
  useEffect(() => {
    if (!zoomedSessionId) return
    function handleKeyDown(event: KeyboardEvent): void {
      if (isAgentLaunchModalActive()) return
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      // Capturing at `document` and stopping the event means ConfirmDialog's own
      // bubble-phase Escape listener can never fire while this overlay is mounted,
      // so whenever the kill dialog is up this handler has to BE that listener --
      // dismiss the dialog (a no-op mid-kill, matching the dialog's guard) instead
      // of closing the zoom out from under it and discarding a failure message.
      if (killDialogOpen) {
        dismissKill()
        return
      }
      void closeZoom()
    }
    document.addEventListener('keydown', handleKeyDown, true)
    return () => document.removeEventListener('keydown', handleKeyDown, true)
  }, [zoomedSessionId, closeZoom, killDialogOpen, dismissKill])

  // Kill or Close from another surface (navigator, tile, the W1 drawer) lands
  // here as `session:removed`; the zoom closes its own view of that id.
  useEffect(() => {
    return window.cfab.events.on('session:removed', (payload) => {
      if (payload.id === zoomedSessionId) void closeZoom()
    })
  }, [zoomedSessionId, closeZoom])

  if (!zoomedSessionId) return null

  // The roster may not have this id yet (e.g. a notification click-through
  // for a session this window's own `sessions.list()` snapshot hasn't
  // re-fetched) -- `TerminalView` itself works from the raw id regardless
  // (RD R6: "resolve on the next tick rather than dropping the request"),
  // so the header just degrades to the bare id until the roster catches up.
  const session = sessions.find((candidate) => candidate.id === zoomedSessionId)

  /** Move semantics: `closeZoom` detaches this interactive view before the pop-out exists, so the pop-out's resize owns the pty size. The id is captured first because the store clears it. */
  async function handlePopOut(): Promise<void> {
    const id = zoomedSessionId
    if (!id) return
    await closeZoom()
    await window.cfab.windows.openTerminalWindow(id)
  }

  return (
    <div className="cfab-cc-zoom-overlay" role="dialog" aria-modal="true">
      <div className="cfab-cc-zoom-overlay__header">
        <span>{session ? sessionLabel(session) : zoomedSessionId}</span>
        <div className="cfab-cc-zoom-overlay__actions">
          <button
            type="button"
            className="cfab-cc-zoom-overlay__action"
            title="Pop out terminal"
            aria-label="Pop out terminal"
            disabled={!session || session.state === 'exited'}
            onClick={() =>
              void handlePopOut().catch((err: unknown) => console.error('[command-center] pop-out failed:', err))
            }
          >
            <ExternalLink size={12} /> Pop out
          </button>
          <button
            type="button"
            className="cfab-cc-zoom-overlay__action"
            title="Kill session"
            aria-label="Kill session"
            disabled={!session || session.state === 'exited'}
            onClick={() => session && requestKill(session)}
          >
            <Skull size={12} /> Kill
          </button>
          <button
            type="button"
            className="cfab-cc-zoom-overlay__close"
            aria-label="Close zoomed session"
            onClick={() => void closeZoom()}
          >
            Esc ✕
          </button>
        </div>
      </div>
      <div className="cfab-cc-zoom-overlay__body">
        <TerminalView
          key={zoomedSessionId}
          sessionId={zoomedSessionId}
          isVisible
          onExited={() => void closeZoom()}
        />
      </div>
      {session && <LaunchConfigurationDetails session={session} />}
      {killDialog}
    </div>
  )
}

export default ZoomedSessionView
