import { createContext, useContext } from 'react'
import type { AgentLaunchSource } from '../../shared/ipc'
import type { Launched, LaunchOptions } from '../../shared/bots/sendBot'

export interface AgentLaunchContextValue {
  openAgentLaunch(source: AgentLaunchSource, options?: LaunchOptions): Promise<Launched>
}

export const AgentLaunchContext = createContext<AgentLaunchContextValue | null>(null)

export function useAgentLaunch(): AgentLaunchContextValue {
  const context = useContext(AgentLaunchContext)
  if (!context) throw new Error('useAgentLaunch must be used within AgentLaunchProvider')
  return context
}
