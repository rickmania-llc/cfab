// The zoomed session: an interactive `TerminalView` over the grid.
import { useEffect, useRef } from 'react'
import TerminalView from '../terminal/TerminalView'
import { BotBar } from '../bots/BotBar'
import { ReopenBar } from '../bots/ReopenBar'
import { useOpenSession, useViewKey } from '../bots/botsStore'
import { useEndBots } from '../bots/useEndBots'
import { useCommandCenterStore } from './commandCenterStore'
import { isAgentLaunchModalActive } from '../terminal/modalActive'
import { LaunchConfigurationDetails } from '../terminal/LaunchConfigurationDetails'

export interface ZoomedSessionViewProps {
  isPageShown: boolean
  onShowBelow?: (id: string) => void
}

export function ZoomedSessionView({ isPageShown, onShowBelow }: ZoomedSessionViewProps) {
  const zoomedSessionId = useCommandCenterStore((state) => state.zoomedSessionId)
  const closeZoom = useCommandCenterStore((state) => state.closeZoom)
  const zoomSession = useCommandCenterStore((state) => state.zoomSession)
  const overlay = useRef<HTMLDivElement>(null)
  // The list may not have this id yet (after a notification click). The terminal works from the id alone.
  const session = useOpenSession(zoomedSessionId)
  const viewKey = useViewKey(zoomedSessionId, session)
  const {
    requestEnd,
    dialog: endDialog,
    isOpen: isAsking,
    dismiss: dismissQuestion
  } = useEndBots({ onEnded: () => closeZoom() })

  // Esc returns to the grid. It is taken in the capture phase because the focused xterm would otherwise send it to
  // the pty and stop it from spreading.
  useEffect(() => {
    // The key belongs to whatever page is in front.
    if (!zoomedSessionId || !isPageShown) return
    function handleKeyDown(event: KeyboardEvent): void {
      if (isAgentLaunchModalActive()) return
      if (event.key !== 'Escape') return
      // The drawer and the dialogs of the same window have an Escape of their own. What the overlay stands in has
      // none: a click beside the terminal, or a question that closes, gives the focus to the page around it.
      const target = event.target as Node
      if (!target.contains(overlay.current) && !overlay.current?.contains(target)) return
      if (event.target instanceof Element && event.target.closest('.cfab-context-menu')) return
      event.preventDefault()
      event.stopPropagation()
      // Stopping the event here also keeps it from the dialog's own Escape listener, so dismiss the dialog.
      if (isAsking) {
        dismissQuestion()
        return
      }
      closeZoom()
    }
    document.addEventListener('keydown', handleKeyDown, true)
    return () => document.removeEventListener('keydown', handleKeyDown, true)
  }, [zoomedSessionId, isPageShown, closeZoom, isAsking, dismissQuestion])

  // A session removed from elsewhere closes its zoom.
  useEffect(() => {
    return window.cfab.events.on('session:removed', (payload) => {
      if (payload.id === zoomedSessionId) closeZoom()
    })
  }, [zoomedSessionId, closeZoom])

  if (!zoomedSessionId) return null

  async function handlePopOut(): Promise<void> {
    const id = zoomedSessionId
    if (!id) return
    closeZoom()
    await window.cfab.windows.openTerminalWindow(id)
  }

  return (
    <div ref={overlay} className="cfab-cc-zoom-overlay" role="dialog" aria-label={session?.name ?? zoomedSessionId}>
      <BotBar
        id={zoomedSessionId}
        session={session}
        places={{ open: onShowBelow, openOnWall: zoomSession }}
        onEnd={(each) => requestEnd([each])}
        onShowBelow={onShowBelow && (() => onShowBelow(zoomedSessionId))}
        onPopOut={() =>
          void handlePopOut().catch((err: unknown) => console.error('[command-center] pop-out failed:', err))
        }
        onClose={() => closeZoom()}
      />
      <div className="cfab-cc-zoom-overlay__body">
        <TerminalView
          key={viewKey}
          sessionId={zoomedSessionId}
          isVisible
          isPageShown={isPageShown}
          onExited={() => {
            // The last picture of a held bot stays, with the way to reopen it.
            if (session?.hold === 'app') closeZoom()
          }}
        />
      </div>
      {session?.hold === 'helper' && (session.look === 'ended' || session.look === 'stopped') && <ReopenBar session={session} />}
      {session && <LaunchConfigurationDetails session={session} />}
      {endDialog}
    </div>
  )
}

export default ZoomedSessionView
