// The planner launches a roadmap surface stages. The desktop never writes a roadmap; each action opens the
// launch dialog with one of these, and nothing runs until the user confirms.

import { workflowIntent, type AgentLaunchAttachment, type InitialIntent } from '../agentLaunch'
import { isEpicArg, isItemId, isRoadmapSlug } from './roadmapIds'

export type RoadmapAction =
  | { kind: 'continue'; epic: string; slug: string }
  | { kind: 'discuss'; epic: string; slug: string; ask: string }
  | { kind: 'create'; epic: string; slug: string; item: string }
  | { kind: 'start'; epic: string }

export interface RoadmapLaunch {
  agentType: 'planner'
  attachment: AgentLaunchAttachment
  intent: InitialIntent
}

/** The staged planner command for an action, or null when any id fails its name rule. */
export function roadmapLaunch(action: RoadmapAction): RoadmapLaunch | null {
  if (!isEpicArg(action.epic)) return null
  if (action.kind === 'start') {
    return { agentType: 'planner', attachment: { type: 'epic', ref: action.epic }, intent: workflowIntent('planner', ` roadmap new ${action.epic}`) }
  }
  if (!isRoadmapSlug(action.slug)) return null
  const ref = `${action.epic}/${action.slug}`
  let suffix = ` roadmap ${ref}`
  if (action.kind === 'discuss') {
    if (!isItemId(action.ask)) return null
    suffix += ` discuss ${action.ask}`
  } else if (action.kind === 'create') {
    if (!isItemId(action.item)) return null
    suffix += ` create ${action.item}`
  }
  return { agentType: 'planner', attachment: { type: 'roadmap', ref }, intent: workflowIntent('planner', suffix) }
}
