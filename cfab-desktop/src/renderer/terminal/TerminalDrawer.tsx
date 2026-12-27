// The bottom drawer, showing one session at a time. Minimizing unmounts the TerminalView, which detaches and
// never kills; reopening attaches again and replays the scrollback.
import { useEffect, type FC } from 'react'
import { ChevronDown, ExternalLink, RotateCcw, Skull, X } from 'lucide-react'
import { dragSashHandlers } from '../workbench/dragSash'
import { useViewportSize } from '../workbench/useViewportSize'
import { useTerminalSessions } from '../hooks/useTerminal'
import { AGENT_TYPE_ICONS } from './agentTypeIcon'
import { sessionLabel } from './sessionLabel'
import { CommandCenterButton } from './CommandCenterButton'
import { TerminalStatusRow } from './TerminalStatusRow'
import { TerminalView } from './TerminalView'
import { useKillSessionConfirm } from './useKillSessionConfirm'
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
  const { sessions } = useTerminalSessions()
  // `drawerHeight` stays the user's preference; only the rendered height is clamped to the viewport, so the
  // dock above never collapses to 0px and a window that grows again gets the preferred height back.
  const { height: viewportHeight } = useViewportSize()
  const fittedHeight = fitDrawerHeight(drawerHeight, viewportHeight)
  const { requestKill, dialog: killDialog } = useKillSessionConfirm({ onKilled: () => closeDrawer() })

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

  const session = sessions.find((info) => info.id === activeSessionId)

  /** A shell respawns directly, an agent through the launch dialog; the drawer rebinds to the new session id. */
  function handleRestart(oldId: string): void {
    const info = sessions.find((candidate) => candidate.id === oldId)
    if (!info) return
    if (info.agentType === 'shell') {
      void window.cfab.sessions.spawn({ agentType: 'shell', cwd: info.cwd })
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

  const Icon = session ? AGENT_TYPE_ICONS[session.agentType] : null

  return (
    <div className="cfab-terminal-drawer" style={{ height: fittedHeight }}>
      <div
        className="cfab-terminal-drawer__sash"
        role="separator"
        aria-orientation="horizontal"
        aria-label="Resize terminal drawer"
        onPointerDown={sash.onPointerDown}
      />
      <div className="cfab-terminal-drawer__header">
        <span className="cfab-terminal-drawer__title" title={session ? sessionLabel(session) : activeSessionId}>
          {Icon && <Icon size={13} aria-hidden="true" />}
          {session ? sessionLabel(session) : activeSessionId}
        </span>
        <div className="cfab-terminal-drawer__actions">
          <CommandCenterButton />
          <button
            type="button"
            className="cfab-terminal-drawer__popout"
            title="Pop out terminal"
            aria-label="Pop out terminal"
            disabled={!session || session.state === 'exited'}
            onClick={() => handlePopOut(activeSessionId)}
          >
            <ExternalLink size={14} />
          </button>
          <button
            type="button"
            className="cfab-terminal-drawer__kill"
            title="Kill session"
            aria-label="Kill session"
            disabled={!session || session.state === 'exited'}
            onClick={() => session && requestKill(session)}
          >
            <Skull size={14} />
          </button>
          <button
            type="button"
            className="cfab-terminal-drawer__minimize"
            title="Minimize terminal"
            aria-label="Minimize terminal"
            onClick={closeDrawer}
          >
            <ChevronDown size={14} />
          </button>
        </div>
      </div>
      <div className="cfab-terminal-drawer__body">
        <TerminalView
          key={activeSessionId}
          sessionId={activeSessionId}
          isVisible={drawerOpen}
        />
      </div>
      {session?.state === 'exited' && (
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
      {session && <TerminalStatusRow session={session} />}
      {session && <LaunchConfigurationDetails session={session} />}
      {killDialog}
    </div>
  )
}

export default TerminalDrawer
