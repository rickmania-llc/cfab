// What a bot is making and what it is doing now, for its card, its desk and its name.

import type { BotHelper, BotJob, BotStep, SessionInfo } from '../ipc'
import type { RunStateSnapshot } from '../types/factory'
import { phaseWord } from './botText'
import { lastDid } from './did'

/** What each helper agent of a planner writes. */
const MAKERS: Record<string, BotStep> = { 'feature-creator': 'frd', 'rd-writer': 'rd', 'plan-writer': 'plan' }

const STEPS: Partial<Record<BotJob, BotStep>> = { factory: 'factory', review: 'review', knowledge: 'document', index: 'index' }

const WRITING: Partial<Record<BotStep, string>> = { frd: 'Writing the FRD', rd: 'Writing the RD', plan: 'Writing the plan' }

/** The newest helper agent with a known type. A plugin's agent has the plugin before its name. */
export function makerOf<Agent extends { type: string }>(agents: readonly Agent[]): { step: BotStep; agent: Agent } | null {
  const known = agents.flatMap((agent) => {
    const type = agent.type.split(':').at(-1) ?? ''
    return Object.hasOwn(MAKERS, type) ? [{ step: MAKERS[type], agent }] : []
  })
  return known.at(-1) ?? null
}

export function madeBy(types: readonly string[]): BotStep | null {
  return makerOf(types.map((type) => ({ type })))?.step ?? null
}

/** The documents that a planner writes, one after the other. */
export interface DocumentsOfFeature {
  hasFrd: boolean
  hasRd: boolean
  hasPlan: boolean
}

function firstMissing(documents: DocumentsOfFeature | undefined): BotStep | null {
  if (!documents) return null
  if (!documents.hasFrd) return 'frd'
  if (!documents.hasRd) return 'rd'
  return documents.hasPlan ? null : 'plan'
}

export function stepOf(job: BotJob | null, making: BotStep | null, documents?: DocumentsOfFeature): BotStep | null {
  if (job !== 'planner') return (job && STEPS[job]) ?? null
  return making ?? firstMissing(documents)
}

/** Where a run is, while it builds or tests; the other phases have nothing to count. */
export function placeInRun(run: Pick<RunStateSnapshot, 'phase' | 'requirements' | 'test_cases'>): string | null {
  const phase = phaseWord(run.phase)
  if (phase === 'Test') return run.test_cases ? `Test case ${run.test_cases.at} of ${run.test_cases.total}` : null
  if (phase !== 'Build') return null
  const { requirements } = run
  const working = requirements.findIndex(({ status }) => status === 'in_progress')
  const at = working >= 0 ? working : requirements.findIndex(({ status }) => status !== 'complete')
  if (at < 0) return null
  const { title } = requirements[at]
  return `Requirement ${at + 1} of ${requirements.length}${title ? `: ${title}` : ''}`
}

/** Null while nobody has counted; an index that has not begun counts none. */
export function countedText(index: SessionInfo['index']): string | null {
  if (!index || index.reason !== null) return null
  return !index.total ? null : `${index.mapped} of ${index.total} folders mapped`
}

export interface DoingFacts {
  look: SessionInfo['look']
  run: SessionInfo['run']
  index: SessionInfo['index']
  making: BotStep | null
  helpers: readonly BotHelper[]
  /** The last change in the store under its work. */
  lastActivity: string
  /** The verbs its record names for its work, the latest last. */
  did: readonly string[]
}

/** The first source that is known. None of them is a request or the bot's own words. */
export function doingOf({ look, run, index, making, helpers, lastActivity, did }: DoingFacts): string {
  if (look === 'working' || look === 'waiting') {
    const inRun = run?.status === 'running' ? run.at : null
    const title = [...helpers].reverse().find((helper) => helper.title !== '')?.title
    return inRun ?? countedText(index) ?? (making && WRITING[making]) ?? title ?? lastActivity
  }
  return run?.status === 'completed' || run?.status === 'completed_with_findings' ? 'Finished the run' : lastDid(did)
}
