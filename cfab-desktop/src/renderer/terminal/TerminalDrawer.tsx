// TerminalDrawer (RD d17-universe-tabs R5) -- the transient, height-
// resizable bottom drawer the terminal re-homes into when the bottom edge
// dock is retired. Plain chrome: it sits where the dock used to (below the
// center dock, above the StatusBar) and is NOT a dockview surface.
//
// -- One terminal at a time (Pinned Decision 3) --
// The dock's in-body tab strip is gone. Every live session is a rail icon
// (`RightRail`); clicking one opens it HERE, replacing whatever was
// showing. There is no tab bar anywhere in this drawer, and no bottom tab
// bar anywhere in the app.
//
// -- Minimize hides it ENTIRELY, and never kills (D:9's detach-not-kill) --
// `closeDrawer()` unmounts this whole component. Unmounting `TerminalView`
// runs its existing cleanup, which `sessions.detach`es -- it never kills --
// so the pty keeps running and keeps its rail icon. Re-opening mounts a
// fresh `TerminalView`, whose unchanged attach -> `getScrollback` ->
// replay-then-live sequence restores the screen from the exact bytes D:6
// buffered. That is the whole re-attach story: no new IPC, no new replay
// path.
//
// -- Salvage, don't rewrite --
// `TerminalView` (attach/replay/fit/WebGL), `TerminalStatusRow`, the
// exited Restart/Close bar and `CommandCenterButton` all move hosts
// UNCHANGED from `TerminalPanel`/`TerminalTabStrip`. Only the visibility
// signal's SOURCE changes: `TerminalView`'s `isVisible` used to come from
// the dockview panel's `onDidVisibilityChange` (plus its group's collapsed
// flag); it now comes from plain drawer state (drawer open AND this
// session is the active one). Height-resize needs no new signal at all --
// `TerminalView`'s own `ResizeObserver` already re-fits and propagates the
// pty resize whenever its container's box changes, which is exactly what
// dragging the sash does.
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
  // The list-refresh convention (`sessions.list()` + `session:state`, no
  // poll) -- shared verbatim with the RightRail's own icons, so the
  // drawer's status row and the rail's dot can never disagree.
  const { sessions } = useTerminalSessions()
  // Whether each session's "press Enter to run" staged-command hint has
  // been cleared yet -- set on that session's FIRST forwarded keystroke
  // (D:9 R4), never re-armed, and independent of drawer open/close.
  // Re-renders on window resize so the fit tracks the live viewport (QC
  // W-2). `drawerHeight` is the user's PREFERENCE and is never rewritten
  // from here; `fittedHeight` is what this render uses, which is what keeps
  // the DockLayout wrapper above from ever resolving to 0px -- while a
  // window that grows again gets the preferred height back.
  const { height: viewportHeight } = useViewportSize()
  const fittedHeight = fitDrawerHeight(drawerHeight, viewportHeight)
  const { requestKill, dialog: killDialog } = useKillSessionConfirm({ onKilled: () => closeDrawer() })

  // Kill or Close from any other surface (a tile, the zoom, a pop-out) lands
  // here as `session:removed`; the drawer closes its own view of that id.
  useEffect(() => {
    return window.cfab.events.on('session:removed', (payload) => {
      if (payload.id === activeSessionId) closeDrawer()
    })
  }, [activeSessionId, closeDrawer])

  const sash = dragSashHandlers({
    axis: 'y',
    size: fittedHeight,
    minSize: DRAWER_HEIGHT_MIN,
    // The absolute max, not `Infinity` (the helper's non-finite sentinel),
    // so this resolves to the current viewport ceiling.
    maxSize: fitDrawerHeight(DRAWER_HEIGHT_MAX, viewportHeight),
    onResize: setDrawerHeight
  })

  const session = sessions.find((info) => info.id === activeSessionId)

  /** Re-spawns a fresh session with the exited one's agentType/attachment/cwd and rebinds the drawer to it (D:9 R3 Notes) -- a new `SessionInfo.id`, no `sessions.kill` needed (the old pty is already gone). */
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

  /** Close on the exited bar is a real remove (the record leaves every window's roster); the drawer minimizes without waiting on the round-trip. */
  function handleClose(id: string): void {
    void window.cfab.sessions.remove(id).catch((err: unknown) => console.error('[terminal] remove failed:', err))
    closeDrawer()
  }

  if (!drawerOpen || !activeSessionId) return null

  /** Move semantics, though main actually sees `openTerminalWindow` first and this drawer's `sessions.detach` second: `closeDrawer()` only schedules the store update, whose unmount is flushed after this handler returns. Safe either way -- the drawer's TerminalView is disposed synchronously on that unmount and can never resize again, while the pop-out's attach waits on a full page load, so the pop-out's first resize is still the last one and owns the pty size. */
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
          // Drawer open AND this session is the active one -- both are
          // guaranteed by the early return above, so this is `true`
          // whenever the view is mounted at all. Minimizing does not flip
          // this flag; it unmounts the view (detach-not-kill).
          isVisible={drawerOpen}
        />
      </div>
      {/* The "process exited" bar, salvaged from `TerminalTabStrip`. Restart
          is unchanged; Close removes the session everywhere (the pty is
          already gone, so nothing is killed) and minimizes the drawer. */}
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
