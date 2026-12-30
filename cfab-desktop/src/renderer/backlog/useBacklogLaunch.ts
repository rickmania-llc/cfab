import { useCallback } from 'react'
import { backlogLaunch, type BacklogAction } from '../../shared/backlog/backlogActions'
import type { AgentClient } from '../../shared/agentLaunch'
import { toastCliError } from '../components/shared'
import { useSendBot } from '../bots/useSendBot'

/** Opens the launch dialog for work on a backlog. False when the user called it off or a name does not fit. */
export function useBacklogLaunch(): (action: BacklogAction, client?: AgentClient) => Promise<boolean> {
  const sendBot = useSendBot()
  return useCallback(async (action, client) => {
    const launch = backlogLaunch(action, client)
    if (!launch) return false
    try {
      return (await sendBot(launch)) !== null
    } catch (error) {
      toastCliError({ message: error instanceof Error ? error.message : String(error) })
      return false
    }
  }, [sendBot])
}
