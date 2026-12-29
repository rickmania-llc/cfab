import { useCallback } from 'react'
import type { SessionInfo, SessionSpawnArgs } from '../../shared/ipc'
import { sendBot, type BotToStart, type StepToStart } from '../../shared/bots/sendBot'
import { toast } from '../components/shared'
import { useAgentLaunch } from '../terminal/AgentLaunchContext'
import { useBotsStore } from './botsStore'
import { showBot } from './openBotStore'
import { askSecondBot } from './secondBotStore'

/** Starts a bot or a shell and goes to its desk. Null when the user thought better of it. */
export function useSendBot(): (wanted: BotToStart | StepToStart) => Promise<SessionInfo | null> {
  const { openAgentLaunch } = useAgentLaunch()
  return useCallback((wanted) => sendBot({
    bots: () => useBotsStore.getState().sessions,
    ask: askSecondBot,
    launch: openAgentLaunch,
    spawnShell: (args: SessionSpawnArgs) => window.cfab.sessions.spawn(args),
    open: showBot,
    handOver: (oldId, newId) => window.cfab.sessions.handOver(oldId, newId),
    tell: toast
  }, wanted), [openAgentLaunch])
}
