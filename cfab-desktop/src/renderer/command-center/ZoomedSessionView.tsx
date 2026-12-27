// The zoomed session: an interactive `TerminalView` over the grid. A window's second attach to a session is ignored,
// so `commandCenterStore.zoomSession` detaches the tile's view before this mounts.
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

  // Esc returns to the grid. It is taken in the capture phase because the focused xterm would otherwise send it to
  // the pty and stop it from spreading.
  useEffect(() => {
    if (!zoomedSessionId) return
    function handleKeyDown(event: KeyboardEvent): void {
      if (isAgentLaunchModalActive()) return
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      // Stopping the event here also keeps it from the kill dialog's own Escape listener, so dismiss the dialog.
      if (killDialogOpen) {
        dismissKill()
        return
      }
      void closeZoom()
    }
    document.addEventListener('keydown', handleKeyDown, true)
    return () => document.removeEventListener('keydown', handleKeyDown, true)
  }, [zoomedSessionId, closeZoom, killDialogOpen, dismissKill])

  // A session removed from elsewhere closes its zoom.
  useEffect(() => {
    return window.cfab.events.on('session:removed', (payload) => {
      if (payload.id === zoomedSessionId) void closeZoom()
    })
  }, [zoomedSessionId, closeZoom])

  if (!zoomedSessionId) return null

  // The list may not have this id yet (after a notification click). The terminal works from the id alone.
  const session = sessions.find((candidate) => candidate.id === zoomedSessionId)

  /** `closeZoom` detaches this view before the pop-out opens, so the pop-out sets the pty size. */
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
