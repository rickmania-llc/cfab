import type { AgentLaunchMetadata, AgentLaunchStartupState } from '../../shared/agentLaunch'

export type LaunchStartupEvent =
  | { type: 'observation-timeout'; at: number }
  | { type: 'setup-observed'; at: number; reasonCode: string }
  | { type: 'setup-invalidated'; at: number }
  | { type: 'exit'; at: number; exitCode: number }
  /** The agent said itself what it does, or a bot of the helper is gone: the note has nothing to add. */
  | { type: 'agent-reported' | 'bot-ended'; at: number }

export function initialLaunchStartup(
  metadata: AgentLaunchMetadata,
  at: number
): AgentLaunchStartupState | undefined {
  return metadata.initialPrompt === undefined
    ? undefined
    : { state: 'queued-at-launch', at, reasonCode: 'positional-prompt' }
}

/** Conservative main-owned state reducer. It never infers submission from output or activity. */
export function reduceLaunchStartup(
  current: AgentLaunchStartupState | undefined,
  event: LaunchStartupEvent
): AgentLaunchStartupState | undefined {
  if (!current || event.type === 'agent-reported' || event.type === 'bot-ended') return undefined
  if (event.type === 'exit') {
    return {
      state: 'exited-unconfirmed',
      at: event.at,
      reasonCode: 'process-exited-before-confirmation',
      exitCode: event.exitCode
    }
  }
  if (event.type === 'setup-observed') {
    return { state: 'awaiting-client-setup', at: event.at, reasonCode: event.reasonCode.slice(0, 128) }
  }
  if (event.type === 'observation-timeout' || event.type === 'setup-invalidated') {
    return {
      state: 'delivery-unknown',
      at: event.at,
      reasonCode: event.type === 'observation-timeout' ? 'observation-window-ended' : 'setup-evidence-invalidated'
    }
  }
  return current
}
