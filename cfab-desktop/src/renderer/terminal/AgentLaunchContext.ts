import { createContext, useContext } from 'react'
import type { AgentLaunchSource, SessionInfo } from '../../shared/ipc'

export type AgentLaunchOpenResult =
  | { kind: 'created'; session: SessionInfo }
  | { kind: 'cancelled' }

export interface AgentLaunchContextValue {
  openAgentLaunch(source: AgentLaunchSource): Promise<AgentLaunchOpenResult>
}

export const AgentLaunchContext = createContext<AgentLaunchContextValue | null>(null)

export function useAgentLaunch(): AgentLaunchContextValue {
  const context = useContext(AgentLaunchContext)
  if (!context) throw new Error('useAgentLaunch must be used within AgentLaunchProvider')
  return context
}
