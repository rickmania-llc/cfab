// sessionLabel (RD d9-terminal-dock R3/R6) -- the one place that formats a
// session's display label (`planner: checkout-v2/cart-sync`, panel-catalog's
// labeling convention), shared by `TerminalTabStrip` (R3) and
// `agents/SessionRow` (R6) so both read identically for the same session.
import type { SessionInfo } from '../../shared/ipc'
import { AGENT_TYPE_LABELS } from './agentTypeIcon'
import { AGENT_CLIENT_LABELS, formatSessionLabel } from '../../shared/agentLaunch'

/** `planner: checkout-v2/cart-sync` for an attached session; the bare agent-type label for a plain/unattached one. */
export function sessionLabel(info: SessionInfo): string {
  return info.agentType === 'shell' ? AGENT_TYPE_LABELS.shell : formatSessionLabel(info)
}

export function sessionClientLabel(info: SessionInfo): 'Claude' | 'Codex' | 'Antigravity' | undefined {
  if (info.agentType === 'shell') return undefined
  return AGENT_CLIENT_LABELS[info.launchMetadata?.client ?? 'claude'] as 'Claude' | 'Codex' | 'Antigravity'
}
