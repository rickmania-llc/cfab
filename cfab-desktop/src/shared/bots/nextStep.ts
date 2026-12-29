// Which bot a feature needs next. One function for the feature's card and page, the Floor, and the bot itself.

import type { BotJob, InitialIntent, SessionAttachment, SessionInfo } from '../ipc'
import type { FactoryRunRef, Feature } from '../types/planning'
import type { FactoryRunSummary } from '../types/factory'
import { workflowIntent } from '../agentLaunch'
import { hasReviewFields, latestRunForPlan, latestSignOff } from '../reviewState'
import { isAtRest } from './botStatus'
import { isInTheMiddle, isWaitingAfterTurn } from './crew'

export type NextStep =
  | { job: 'planner'; why: 'follow-up'; runId: string; path: string }
  | { job: 'review'; runId: string; blocked: string | null }
  | { job: 'factory'; plan: string }
  | { job: 'planner'; why: 'write'; missing: 'rd' | 'plan' }

/** A run that the factory still has a folder for. */
export type KnownRun = Pick<FactoryRunSummary, 'run_id' | 'status' | 'epic_slug' | 'feature_slug' | 'plan_path'>

export interface StepFacts {
  epic: string
  feature: Pick<Feature, 'slug' | 'type' | 'status' | 'frd_content' | 'rds' | 'plans' | 'factory_runs' | 'folder'>
  runs: readonly KnownRun[]
}

export const FOLDER_GONE = "This run's folder was cleaned up; the review needs it"
const HAND_OFF_FILE = 'backlog-handoff.md'

/** The feature that a run builds. */
export function workOfRun({ epic_slug, feature_slug, plan_path }: Pick<KnownRun, 'epic_slug' | 'feature_slug' | 'plan_path'>): { epic: string; feature: string } | null {
  if (epic_slug && feature_slug) return { epic: epic_slug, feature: feature_slug }
  const [, epic, feature] = /planning\/epics\/([^/]+)\/features\/([^/]+)\/plans\//.exec((plan_path ?? '').replace(/\\/g, '/')) ?? []
  return epic && feature ? { epic, feature } : null
}

function isOfFeature(run: KnownRun, epic: string, feature: string): boolean {
  const work = workOfRun(run)
  return work?.epic === epic && work.feature === feature
}

const goesOn = ({ status }: { status: string }): boolean => status === 'pending' || status === 'running'
const cameToNothing = ({ status }: FactoryRunRef): boolean => status === 'failed' || status === 'cancelled'

/** Also one that the factory has not recorded with the feature yet; of a recorded one the folder knows more. */
export function hasRunThatGoesOn({ epic, feature, runs }: Pick<StepFacts, 'epic' | 'runs'> & { feature: Pick<Feature, 'slug' | 'factory_runs'> }): boolean {
  const known = new Set(runs.map(({ run_id }) => run_id))
  return runs.some((run) => goesOn(run) && isOfFeature(run, epic, feature.slug))
    || feature.factory_runs.some((run) => goesOn(run) && !known.has(run.run_id))
}

/** The run whose follow-up waits longest. */
function openFollowUp(runs: readonly FactoryRunRef[]): FactoryRunRef | null {
  const isOpen = ({ hand_off, follow_up }: FactoryRunRef): boolean => (hand_off ? hand_off.state === 'open' : follow_up !== undefined)
  const signedAt = (run: FactoryRunRef): number => Date.parse(latestSignOff(run)?.signed_at ?? run.hand_off?.signed_at ?? '') || 0
  return runs.filter(isOpen).sort((one, other) => signedAt(one) - signedAt(other))[0] ?? null
}

/** The latest run of each plan that nobody has signed. Runs from before there were reviews are none. */
export function unsignedRuns({ plans, factory_runs }: Pick<Feature, 'plans' | 'factory_runs'>): FactoryRunRef[] {
  const latest = plans.map(({ slug }) => latestRunForPlan(factory_runs, slug))
  return latest.filter((run) => run !== null).filter((run) => !cameToNothing(run) && hasReviewFields(run) && !latestSignOff(run))
}

export function runToReview(feature: Pick<Feature, 'plans' | 'factory_runs'>): FactoryRunRef | null {
  return unsignedRuns(feature)[0] ?? null
}

export function nextStep(facts: StepFacts): NextStep | null {
  const { feature, runs } = facts
  if (feature.type === 'dev_frd' || feature.status === 'archived' || hasRunThatGoesOn(facts)) return null
  const followUp = openFollowUp(feature.factory_runs)
  if (followUp) {
    return { job: 'planner', why: 'follow-up', runId: followUp.run_id, path: `${feature.folder}/factory-runs/${followUp.run_id}/${HAND_OFF_FILE}` }
  }
  const unsigned = runToReview(feature)
  if (unsigned) return { job: 'review', runId: unsigned.run_id, blocked: runs.some(({ run_id }) => run_id === unsigned.run_id) ? null : FOLDER_GONE }
  const finished = feature.plans.filter(({ status }) => status === 'complete')
  const unbuilt = finished.find((plan) => !plan.executed && feature.factory_runs.every((run) => run.plan_slug !== plan.slug || cameToNothing(run)))
  if (unbuilt) return { job: 'factory', plan: unbuilt.slug }
  if (feature.frd_content.trim() === '' || finished.length > 0) return null
  return { job: 'planner', why: 'write', missing: feature.rds.some(({ status }) => status === 'complete') ? 'plan' : 'rd' }
}

const BUTTONS: Record<NextStep['job'], string> = { planner: 'Send a planner', review: 'Send a reviewer', factory: 'Send to factory' }

/** Null while the feature or the runs are still being read: a wrong button that flashes can be clicked. */
export function stepButton(facts: StepFacts | undefined): { step: NextStep; label: string; reason: string | null } | null {
  const step = facts ? nextStep(facts) : null
  return step && { step, label: BUTTONS[step.job], reason: step.job === 'review' ? step.blocked : null }
}

export function stepTitle({ job }: NextStep, feature: string): string {
  return job === 'factory' ? `Send ${feature} to the factory` : `${BUTTONS[job]} to ${feature}`
}

/** What is handed over, and what each of the two bots has to do with it. */
export interface HandedOver {
  document: string
  did: string
  does: string
}

export function handedOver(step: NextStep, feature: string): HandedOver {
  if (step.job === 'factory') return { document: `${feature} plan`, did: 'Wrote the plan', does: 'Builds it' }
  if (step.job === 'review') return { document: `${feature} run`, did: 'Built it', does: 'Reviews it' }
  if (step.why === 'follow-up') return { document: `${feature} follow-up`, did: 'Reviewed it', does: 'Plans what is left' }
  return step.missing === 'rd'
    ? { document: `${feature} FRD`, did: 'Wrote the FRD', does: 'Writes the RD' }
    : { document: `${feature} RD`, did: 'Wrote the FRD', does: 'Writes the plan' }
}

export interface StepRequest {
  agentType: NextStep['job']
  attachment: SessionAttachment
  intent: InitialIntent
}

/** What the new bot is asked; a feature on a roadmap has its follow-up handled there, as the review prints it. */
export function requestOf(step: NextStep, { epic, feature }: Pick<StepFacts, 'epic'> & { feature: Pick<Feature, 'slug' | 'factory_runs'> }): StepRequest {
  const suffixOf = (): string => {
    if (step.job === 'factory') return ` run for feature: ${feature.slug} in epic: ${epic}`
    if (step.job === 'review') return ` ${step.runId}`
    if (step.why === 'write') return ` create ${step.missing === 'rd' ? 'rds' : 'plans'} for feature: ${feature.slug} in epic: ${epic}`
    const roadmap = feature.factory_runs.find(({ run_id }) => run_id === step.runId)?.follow_up?.roadmap
    return `${roadmap ? ` roadmap ${epic}/${roadmap}` : ''} handle the review hand-off in ${step.path}`
  }
  return { agentType: step.job, attachment: { type: 'feature', ref: `${epic}/${feature.slug}` }, intent: workflowIntent(step.job, suffixOf()) }
}

const isLinked = ({ link }: SessionInfo, epic: string, feature: string): boolean => link?.here === true && link.epic === epic && link.feature === feature

/** It has nothing to do, or a planner waits for a word, and there is a feature here that may need another bot now. */
export function hasFinished(bot: SessionInfo): boolean {
  const isDone = isAtRest(bot) || (bot.job === 'planner' && isWaitingAfterTurn(bot))
  return isDone && bot.link?.here === true && bot.link.inBranch && bot.link.feature !== undefined
}

const JOB_BEFORE: Record<NextStep['job'], BotJob> = { factory: 'planner', review: 'factory', planner: 'review' }

/** The bot whose card has the button, else the latest one at rest that did the step before. */
export function whoHandsOver(step: NextStep, work: { epic: string; feature: string }, bots: readonly SessionInfo[], from?: SessionInfo): SessionInfo | null {
  if (from && isLinked(from, work.epic, work.feature)) return from
  const isWriting = step.job === 'planner' && step.why === 'write'
  const didBefore = ({ job, link }: SessionInfo): boolean => (isWriting
    ? job === 'planner' && (link?.did ?? []).some((verb) => verb === 'create-feature' || verb === 'refine-frd')
    : job === JOB_BEFORE[step.job])
  const resting = bots.filter((bot) => isLinked(bot, work.epic, work.feature) && didBefore(bot) && (isAtRest(bot) || isWaitingAfterTurn(bot)))
  return resting.sort((one, other) => other.since - one.since)[0] ?? null
}

const JOBS: Record<BotJob, string> = { planner: 'planner', factory: 'factory bot', review: 'reviewer', knowledge: 'knowledge bot', index: 'index bot' }

export interface HandOverBox {
  label: string
  isTicked: boolean
  /** Why it cannot be ticked now. */
  reason: string | null
}

/** The box of the dialog for the old bot as it is now; null without one. */
export function handOverBox(old: SessionInfo | null | undefined, job: BotJob, isWanted: boolean): HandOverBox | null {
  if (!old || old.look === 'ended' || old.look === 'stopped') return null
  const reason = isInTheMiddle(old) ? 'It is still working.' : null
  return { label: `End the ${old.job ? JOBS[old.job] : 'bot'} once the ${JOBS[job]} has started`, isTicked: isWanted && reason === null, reason }
}

export interface SecondBot {
  bot: SessionInfo
  text: string
}

/** A bot that has the same job on the same feature already. *leaving* is about to end, so it is none. */
export function secondBot(job: BotJob, work: { epic: string; feature: string }, name: string, bots: readonly SessionInfo[], leaving: string | null): SecondBot | null {
  const others = bots.filter((bot) => bot.job === job && bot.id !== leaving && isLinked(bot, work.epic, work.feature)
    && (bot.look === 'working' || bot.look === 'waiting' || isAtRest(bot)))
  const [first] = [...others].sort((one, other) => one.place - other.place)
  if (!first) return null
  const word = JOBS[job]
  return { bot: first, text: others.length === 1 ? `A ${word} is already on ${name}.` : `${others.length} ${word}s are already on ${name}.` }
}

