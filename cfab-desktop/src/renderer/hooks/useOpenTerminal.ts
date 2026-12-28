import { useCallback } from 'react'
import type { InitialIntent, SessionAttachment, SessionInfo, SessionSpawnArgs, WorkflowName } from '../../shared/ipc'
import { openBot } from '../bots/openBot'
import { useAgentLaunch } from '../terminal/AgentLaunchContext'

export { TERMINAL_SPAWN_OPTIONS } from '../terminal/terminalSpawnOptions'
export type { TerminalSpawnOption } from '../terminal/terminalSpawnOptions'

/** Starts a session and opens it over the pages. An agent session goes through the launch dialog, which can be cancelled. */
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
      openBot(result.session.id)
      return result.session
    }
    const info = await window.cfab.sessions.spawn(args as SessionSpawnArgs)
    openBot(info.id)
    return info
  }, [openAgentLaunch])
}
