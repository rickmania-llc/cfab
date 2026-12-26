// useOpenTerminal / useResumeTerminal (RD d9-terminal-dock R3 spawn/resume
// wiring; the frozen hook re-backed onto `sessions.*`, finalized at R7).
// Re-implements `hooks/useOpenTerminal.ts`'s exported hook NAMES
// (`cfab-ui/frontend/src/hooks/useOpenTerminal.ts`, re-implemented, never
// imported -- Port-Source Facts) against `sessions.spawn` instead of the
// port's `terminalStore.openTerminal`/modal-open side effect: there never
// was a `TerminalModal` in this fresh scaffold to sever from (R7's
// Severance item 7 has nothing to retire here), so this hook is written
// directly against the docked-panel-only shape from the start --
// `sessions.spawn` + the terminal store + revealing the terminal surface,
// never a modal. (D:17 R5 re-homed that surface from the bottom dock to
// the drawer: `terminalStore.openInDrawer` + `revealTerminalDrawer`. The
// `terminalStore.openSession`/`revealTerminalDock` this once named were
// deleted with the dock -- I-16.)
//
// Every caller that would have opened the port's modal -- `QuickActionButton`
// (R3's split menu here; R6's agents-navigator spawner) and, in later
// features, card affordances (D:10/D:11) -- goes through this ONE hook, so
// the fan-in onto `sessions.spawn` has exactly one call site to audit.
import { useCallback } from 'react'
import type { InitialIntent, SessionAttachment, SessionInfo, SessionSpawnArgs, WorkflowName } from '../../shared/ipc'
import { useTerminalStore } from '../terminal/terminalStore'
import { useAgentLaunch } from '../terminal/AgentLaunchContext'

// `TERMINAL_SPAWN_OPTIONS`/`TerminalSpawnOption` now live in the workbench-free
// leaf module `terminal/terminalSpawnOptions` (QC W-3: keep the constant out
// of any bundle that must not carry this module's `useWorkbenchStore`/
// `dockviewApi` coupling -- e.g. the Command Center's W2 chunk). Re-exported
// here verbatim so every existing W1 importer keeps the same import path.
export { TERMINAL_SPAWN_OPTIONS } from '../terminal/terminalSpawnOptions'
export type { TerminalSpawnOption } from '../terminal/terminalSpawnOptions'

/**
 * Shows `sessionId` in the bottom terminal drawer, opening the drawer if it
 * was minimized (D:17 R5). The session's rail icon needs no registration
 * step -- the RightRail derives its icons from `sessions.list()`, so a
 * freshly-spawned session already has one by the time this runs.
 *
 * Never racy against app startup the way `revealTerminalDock` was: this
 * touches only Zustand state, not a dockview api that may not exist yet.
 */
function revealTerminalDrawer(sessionId: string): void {
  useTerminalStore.getState().openInDrawer(sessionId)
}

/**
 * `useOpenTerminal()` -- spawns a NEW session (`sessions.spawn`) and shows
 * it in the terminal drawer, replacing the port's
 * `openTerminal(prompt?, title?) -> {isOpen:true, ...}` modal side effect.
 * Returns the full `SessionInfo` (main-owned id + everything else the
 * caller might want, e.g. a toast on failure).
 */
export type OpenTerminalArgs =
  | { agentType: 'shell'; cwd?: string }
  | {
      agentType: WorkflowName
      intent: InitialIntent
      attachment?: SessionAttachment
      cwd?: string
    }

export type OpenTerminalResult = SessionInfo | { cancelled: true }

export function useOpenTerminal(): (args: OpenTerminalArgs) => Promise<OpenTerminalResult> {
  const { openAgentLaunch } = useAgentLaunch()
  return useCallback(async (args: OpenTerminalArgs) => {
    if (args.agentType !== 'shell') {
      const result = await openAgentLaunch({ kind: 'new', ...args })
      if (result.kind === 'cancelled') return { cancelled: true }
      revealTerminalDrawer(result.session.id)
      return result.session
    }
    const info = await window.cfab.sessions.spawn(args as SessionSpawnArgs)
    revealTerminalDrawer(info.id)
    return info
  }, [openAgentLaunch])
}

/**
 * `useResumeTerminal()` -- re-opens an ALREADY-SPAWNED session (e.g. the
 * agents-navigator's "Jump to terminal" row action, R6) in the drawer.
 * No `sessions.spawn` call (the session already exists in D:6's registry);
 * `TerminalView`'s own mount-time `attach` + `getScrollback` sequence (R1)
 * is what actually replays its scrollback once the drawer renders -- this
 * hook only needs to make the drawer show that session.
 */
export function useResumeTerminal(): (sessionId: string) => void {
  return useCallback((sessionId: string) => {
    revealTerminalDrawer(sessionId)
  }, [])
}
