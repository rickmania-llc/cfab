import type { SessionInfo } from '../../shared/ipc'
import { AGENT_TYPE_LABELS } from './agentTypeIcon'
import { AGENT_CLIENT_LABELS, formatSessionLabel } from '../../shared/agentLaunch'

/** `Claude planner: my-epic/my-feature`, without the ref when unattached; a shell is just `Shell`. */
export function sessionLabel(info: SessionInfo): string {
  return info.agentType === 'shell' ? AGENT_TYPE_LABELS.shell : formatSessionLabel(info)
}

export function sessionClientLabel(info: SessionInfo): 'Claude' | 'Codex' | 'Antigravity' | undefined {
  if (info.agentType === 'shell') return undefined
  return AGENT_CLIENT_LABELS[info.launchMetadata?.client ?? 'claude'] as 'Claude' | 'Codex' | 'Antigravity'
}
