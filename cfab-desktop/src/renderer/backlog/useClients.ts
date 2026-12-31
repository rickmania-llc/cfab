import { useEffect, useState } from 'react'
import { offeredClients, type AgentClient } from '../../shared/agentLaunch'

/** The clients that are switched on; the first one is what the launch dialog would begin with. */
export function useClients(): readonly AgentClient[] {
  const [clients, setClients] = useState<readonly AgentClient[]>([])
  useEffect(() => {
    let isGone = false
    void window.cfab.settings.get().then(({ agentLaunch }) => {
      const offered = offeredClients(agentLaunch)
      const preferred = offered.filter((client) => client === agentLaunch.preferredClient)
      if (!isGone) setClients([...preferred, ...offered.filter((client) => !preferred.includes(client))])
    }).catch(() => {})
    return () => { isGone = true }
  }, [])
  return clients
}
