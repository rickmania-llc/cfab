// The bots that a backlog starts. Each request names only a project, items or a proposal: a title or the text of a
// list could be read as an instruction there.

import { workflowIntent, type AgentClient, type AgentLaunchAttachment, type InitialIntent, type NonShellAgentType } from '../agentLaunch'
import { isEpicArg } from '../roadmap/roadmapIds'
import { isItemName, isProjectId, isProposalId } from './backlogIds'

export type BacklogAction =
  | { kind: 'plan'; project: string; items: readonly string[]; /** Null when the planner is to ask. */ epic: string | null; as: 'one' | 'groups' }
  | { kind: 'check'; project: string; items: readonly string[] }
  | { kind: 'compare'; project: string; proposal: string }
  | { kind: 'fill'; project: string; proposal: string }

export interface BacklogLaunch {
  agentType: NonShellAgentType
  attachment: AgentLaunchAttachment
  intent: InitialIntent
  name: string
  client?: AgentClient
}

const counted = (items: readonly string[]): string => `${items.length} ${items.length === 1 ? 'item' : 'items'}`

/** The launch for an action, or null when a name in it does not fit the CLI's rules. */
export function backlogLaunch(action: BacklogAction, client?: AgentClient): BacklogLaunch | null {
  const { project } = action
  if (!isProjectId(project)) return null
  const onProject: AgentLaunchAttachment = { type: 'project', ref: project }
  const review = (suffix: string, name: string): BacklogLaunch =>
    ({ agentType: 'review', attachment: onProject, intent: workflowIntent('backlog', suffix), name, client })
  if (action.kind === 'compare' || action.kind === 'fill') {
    if (!isProposalId(action.proposal)) return null
    return review(` ${action.kind} ${project} proposal ${action.proposal}`, action.kind === 'compare' ? `Compare a list with ${project}` : `First fill of ${project}`)
  }
  const { items } = action
  if (items.length === 0 || !items.every(isItemName)) return null
  if (action.kind === 'check') return review(` check ${project} ${items.join(' ')}`, `Check ${counted(items)} of ${project}`)
  const { epic } = action
  if (epic !== null && !isEpicArg(epic)) return null
  return {
    agentType: 'planner',
    attachment: epic === null ? onProject : { type: 'epic', ref: epic },
    intent: workflowIntent('planner', ` plan backlog items ${items.join(',')}${epic === null ? '' : ` epic ${epic}`} as ${action.as}`),
    name: `Plan ${counted(items)} of ${project}`,
    client
  }
}

/** Sends the bot for a proposal that was just made. When the user calls it off, nobody would ever look at it. */
export async function sendForProposal<Bot>(send: () => Promise<Bot | null>, discard: () => Promise<unknown>): Promise<Bot | null> {
  const bot = await send()
  if (bot === null) await discard()
  return bot
}
