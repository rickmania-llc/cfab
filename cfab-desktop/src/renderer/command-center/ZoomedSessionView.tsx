// The zoomed session: an interactive `TerminalView` over the grid. A window's second attach to a session is ignored,
// so `commandCenterStore.zoomSession` detaches the tile's view before this mounts.
import { useEffect } from 'react'
import TerminalView from '../terminal/TerminalView'
import { BotBar } from '../bots/BotBar'
import { useOpenSession } from '../bots/botsStore'
import { useKillSessionConfirm } from '../terminal/useKillSessionConfirm'
import { useCommandCenterStore } from './commandCenterStore'
import './command-center.css'
import { isAgentLaunchModalActive } from '../terminal/modalActive'
import { LaunchConfigurationDetails } from '../terminal/LaunchConfigurationDetails'

export function ZoomedSessionView() {
  const zoomedSessionId = useCommandCenterStore((state) => state.zoomedSessionId)
  const closeZoom = useCommandCenterStore((state) => state.closeZoom)
  // The list may not have this id yet (after a notification click). The terminal works from the id alone.
  const session = useOpenSession(zoomedSessionId)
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

  /** `closeZoom` detaches this view before the pop-out opens, so the pop-out sets the pty size. */
  async function handlePopOut(): Promise<void> {
    const id = zoomedSessionId
    if (!id) return
    await closeZoom()
    await window.cfab.windows.openTerminalWindow(id)
  }

  return (
    <div className="cfab-cc-zoom-overlay" role="dialog" aria-modal="true">
      <BotBar
        id={zoomedSessionId}
        session={session}
        onEnd={requestKill}
        onPopOut={() =>
          void handlePopOut().catch((err: unknown) => console.error('[command-center] pop-out failed:', err))
        }
        onClose={() => void closeZoom()}
      />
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
