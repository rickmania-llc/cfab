import { useCallback } from 'react'
import type { InitialIntent, SessionAttachment, SessionInfo, SessionSpawnArgs, WorkflowName } from '../../shared/ipc'
import { useTerminalStore } from '../terminal/terminalStore'
import { useAgentLaunch } from '../terminal/AgentLaunchContext'

export { TERMINAL_SPAWN_OPTIONS } from '../terminal/terminalSpawnOptions'
export type { TerminalSpawnOption } from '../terminal/terminalSpawnOptions'

/** Touches only store state, so it is safe before the dockview api exists. */
function revealTerminalDrawer(sessionId: string): void {
  useTerminalStore.getState().openInDrawer(sessionId)
}

/** Opens a new session in the drawer. An agent session goes through the launch dialog, which can be cancelled. */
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

/** Shows an existing session in the drawer; `TerminalView` replays its scrollback when it mounts. */
export function useResumeTerminal(): (sessionId: string) => void {
  return useCallback((sessionId: string) => {
    revealTerminalDrawer(sessionId)
  }, [])
}
