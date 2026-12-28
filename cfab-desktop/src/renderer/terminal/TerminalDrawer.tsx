// The bottom drawer, showing one session at a time. Minimizing unmounts the TerminalView, which detaches and
// never kills; reopening attaches again and replays the scrollback.
import { useEffect, type FC } from 'react'
import { RotateCcw, X } from 'lucide-react'
import { dragSashHandlers } from '../workbench/dragSash'
import { useViewportSize } from '../workbench/useViewportSize'
import { BotBar } from '../bots/BotBar'
import { ReopenBar } from '../bots/ReopenBar'
import { useOpenSession, useViewKey } from '../bots/botsStore'
import { useEndBots } from '../bots/useEndBots'
import { TerminalStatusRow } from './TerminalStatusRow'
import { TerminalView } from './TerminalView'
import { DRAWER_HEIGHT_MAX, DRAWER_HEIGHT_MIN, fitDrawerHeight, useTerminalStore } from './terminalStore'
import './terminal.css'
import { useAgentLaunch } from './AgentLaunchContext'
import { LaunchConfigurationDetails } from './LaunchConfigurationDetails'

export const TerminalDrawer: FC = () => {
  const drawerOpen = useTerminalStore((state) => state.drawerOpen)
  const activeSessionId = useTerminalStore((state) => state.activeSessionId)
  const drawerHeight = useTerminalStore((state) => state.drawerHeight)
  const setDrawerHeight = useTerminalStore((state) => state.setDrawerHeight)
  const closeDrawer = useTerminalStore((state) => state.closeDrawer)
  const replaceSession = useTerminalStore((state) => state.replaceSession)
  const { openAgentLaunch } = useAgentLaunch()
  // `drawerHeight` stays the user's preference; only the rendered height is clamped to the viewport, so the
  // dock above never collapses to 0px and a window that grows again gets the preferred height back.
  const { height: viewportHeight } = useViewportSize()
  const fittedHeight = fitDrawerHeight(drawerHeight, viewportHeight)
  const { requestEnd, dialog: endDialog } = useEndBots({ onEnded: () => closeDrawer() })

  // A session can be removed from another window, so the drawer closes its view of it.
  useEffect(() => {
    return window.cfab.events.on('session:removed', (payload) => {
      if (payload.id === activeSessionId) closeDrawer()
    })
  }, [activeSessionId, closeDrawer])

  const sash = dragSashHandlers({
    axis: 'y',
    size: fittedHeight,
    minSize: DRAWER_HEIGHT_MIN,
    // Bounded by what fits now. Not `Infinity`: the fit treats a non-finite size as bad and returns the default.
    maxSize: fitDrawerHeight(DRAWER_HEIGHT_MAX, viewportHeight),
    onResize: setDrawerHeight
  })

  const session = useOpenSession(activeSessionId)
  const viewKey = useViewKey(activeSessionId, session)

  /** A shell respawns directly, an agent through the launch dialog; the drawer rebinds to the new session id. */
  function handleRestart(oldId: string): void {
    if (!session) return
    if (session.agentType === 'shell') {
      void window.cfab.sessions.spawn({ agentType: 'shell', cwd: session.cwd })
        .then((next) => replaceSession(oldId, next.id))
        .catch((err: unknown) => console.error('[terminal] restart failed:', err))
      return
    }
    void openAgentLaunch({ kind: 'restart', sessionId: oldId })
      .then((result) => {
        if (result.kind === 'created') replaceSession(oldId, result.session.id)
      })
      .catch((err: unknown) => console.error('[terminal] restart failed:', err))
  }

  /** Removes the record from every window; the drawer minimizes without waiting for that. */
  function handleClose(id: string): void {
    void window.cfab.sessions.remove(id).catch((err: unknown) => console.error('[terminal] remove failed:', err))
    closeDrawer()
  }

  if (!drawerOpen || !activeSessionId) return null

  /**
   * `closeDrawer()` only schedules the unmount, so main can see the window open before this view's detach. The
   * pop-out still owns the pty size: this view is disposed on unmount, and the pop-out attaches after a page load.
   */
  function handlePopOut(id: string): void {
    closeDrawer()
    void window.cfab.windows
      .openTerminalWindow(id)
      .catch((err: unknown) => console.error('[terminal] pop-out failed:', err))
  }

  function handleOpenOnWall(id: string): void {
    closeDrawer()
    void window.cfab.windows
      .openCommandCenter(id)
      .catch((err: unknown) => console.error('[terminal] opening on the wall failed:', err))
  }

  return (
    <div className="cfab-terminal-drawer" style={{ height: fittedHeight }}>
      <div
        className="cfab-terminal-drawer__sash"
        role="separator"
        aria-orientation="horizontal"
        aria-label="Resize terminal drawer"
        onPointerDown={sash.onPointerDown}
      />
      <BotBar
        id={activeSessionId}
        session={session}
        onEnd={(each) => requestEnd([each])}
        onOpenOnWall={() => handleOpenOnWall(activeSessionId)}
        onPopOut={() => handlePopOut(activeSessionId)}
        onHide={closeDrawer}
      />
      <div className="cfab-terminal-drawer__body">
        <TerminalView
          key={viewKey}
          sessionId={activeSessionId}
          isVisible={drawerOpen}
        />
      </div>
      {session?.hold === 'app' && session.state === 'exited' && (
        <div className="cfab-terminal-exited-bar" role="status">
          <span>Process exited</span>
          <div className="cfab-terminal-exited-bar__actions">
            <button
              type="button"
              className="cfab-terminal-exited-bar__btn"
              onClick={() => handleRestart(session.id)}
            >
              <RotateCcw size={12} /> Restart
            </button>
            <button
              type="button"
              className="cfab-terminal-exited-bar__btn"
              onClick={() => handleClose(session.id)}
            >
              <X size={12} /> Close
            </button>
          </div>
        </div>
      )}
      {session?.hold === 'helper' && (session.look === 'ended' || session.look === 'stopped') && <ReopenBar session={session} />}
      {session && <TerminalStatusRow session={session} />}
      {session && <LaunchConfigurationDetails session={session} />}
      {endDialog}
    </div>
  )
}

export default TerminalDrawer
