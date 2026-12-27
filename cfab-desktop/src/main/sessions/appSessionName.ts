// Names for the sessions that the app holds itself.

import type { AgentClient, SessionAgentType, SessionAttachment } from '../../shared/ipc'
import { folderName, makeName } from '../../shared/bots/botText'

/** A shell has the name of its folder, any other the one CFAB makes from job and work. */
export function madeName(
  agentType: SessionAgentType,
  client: AgentClient | undefined,
  attachment: SessionAttachment | undefined,
  cwd: string
): string {
  if (agentType === 'shell') return folderName(cwd)
  const link = attachment ? { [attachment.type]: attachment.ref.split('/').pop() } : null
  return makeName({ job: agentType === 'agent' ? null : agentType, agent: client ?? null, link, folder: cwd })
}
