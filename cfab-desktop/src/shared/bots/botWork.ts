// What a bot works on, as something that has a page.

import type { EntityRef } from '../entity'
import type { BotLink, BotStep, InitialIntent, SessionAttachment, SessionInfo, WorkflowName } from '../ipc'
import type { Feature, FeatureSummary } from '../types/planning'
import { workflowIntent } from '../agentLaunch'
import { executedHolds } from '../reviewState'
import { NO_WORK_YET, workText } from './botText'
import { byPlace, isOver } from './crew'
import { FOLDER_GONE, hasRunThatGoesOn, runToReview, type KnownRun } from './nextStep'

/** The page of the work; null for work of another store, which this app cannot show. */
export function entityOfLink(link: BotLink | undefined): EntityRef | null {
  if (!link?.here || !link.inBranch) return null
  const { kind, epic, feature, roadmap, project, runId } = link
  if (kind === 'run' && runId) return { entityType: 'run', ref: { run: runId } }
  if (kind === 'project' && project) return { entityType: 'project', ref: { project } }
  if (!epic) return null
  if (kind === 'feature' && feature) return { entityType: 'feature', ref: { epic, feature } }
  if (kind === 'roadmap' && roadmap) return { entityType: 'roadmap', ref: { epic, roadmap } }
  return kind === 'epic' ? { entityType: 'epic', ref: { epic } } : null
}

/** The words of a bot's tag, and what its tooltip adds. */
export function workTag(bot: Pick<SessionInfo, 'link' | 'cwd'>): { text: string; tooltip: string } {
  if (!bot.link) return { text: NO_WORK_YET, tooltip: `${NO_WORK_YET}, in ${bot.cwd}` }
  const text = workText(bot)
  if (!bot.link.inBranch) return { text, tooltip: `${text}. Not in the branch that is open now` }
  return { text, tooltip: entityOfLink(bot.link) ? `Go to ${text}` : text }
}

/** A run also names the session that works on it. A bot by itself is on whatever it is on. */
export type Work =
  | { kind: 'epic'; epic: string }
  | { kind: 'feature'; epic: string; feature: string }
  | { kind: 'roadmap'; epic: string; roadmap: string }
  | { kind: 'project'; project: string }
  | { kind: 'run'; runId: string; sessionId: string | null }
  | { kind: 'bot'; id: string }

function isOn({ id, link }: SessionInfo, work: Work): boolean {
  if (work.kind === 'bot') return work.id === id
  if (work.kind === 'run' && work.sessionId === id) return true
  if (!link?.here) return false
  switch (work.kind) {
    case 'epic': return link.epic === work.epic
    // A run of a feature is work on that feature, so its kind does not matter here.
    case 'feature': return link.epic === work.epic && link.feature === work.feature
    case 'roadmap': return link.epic === work.epic && link.roadmap === work.roadmap
    case 'project': return link.project === work.project
    case 'run': return link.runId === work.runId
  }
}

/** Those that need the user first, then by place. */
export function botsOn(sessions: readonly SessionInfo[], work: Work): SessionInfo[] {
  return sessions.filter((bot) => bot.look !== 'ended' && isOn(bot, work))
    .sort((one, other) => Number(one.need === null) - Number(other.need === null) || byPlace(one, other))
}

/** An open epic leaves the bots on what is in it to the rows below. */
export function botsInRow(sessions: readonly SessionInfo[], epic: string, isOpen: boolean): SessionInfo[] {
  const bots = botsOn(sessions, { kind: 'epic', epic })
  return isOpen ? bots.filter(({ link }) => link?.kind === 'epic') : bots
}

export function facesOf<Bot>(bots: readonly Bot[], most: number): { faces: Bot[]; more: string | null } {
  return { faces: bots.slice(0, most), more: bots.length > most ? `+${bots.length - most}` : null }
}

/** The faces at a node of a graph. */
export const NODE_FACES = 2
export const NODE_FACE_SIZE = 18

export type CardRow = 'rds' | 'plans'

const ROW_OF_STEP: Partial<Record<BotStep, CardRow>> = { rd: 'rds', plan: 'plans', factory: 'plans', review: 'plans' }

/** Where each bot on a feature stands on its card: beside the count of what it makes, else in the foot. */
export function botsOnCard(bots: readonly SessionInfo[]): Record<CardRow | 'foot', SessionInfo[]> {
  const at = (row: CardRow | undefined): SessionInfo[] => bots.filter(({ step }) => (step ? ROW_OF_STEP[step] : undefined) === row)
  return { rds: at('rds'), plans: at('plans'), foot: at(undefined) }
}

export interface RowOnCard {
  current: number
  total: number
  bots: SessionInfo[]
}

function countOf(items: Feature['rds'] | Feature['plans'] | undefined, progress: string | undefined): Omit<RowOnCard, 'bots'> {
  if (items) return { current: items.filter(({ status }) => status === 'complete').length, total: items.length }
  const [, current = 0, total = 0] = /^\s*(\d+)\s*\/\s*(\d+)\s*$/.exec(progress ?? '') ?? []
  return { current: Number(current), total: Number(total) }
}

/** The rows of a feature: there for what exists and for a bot that makes the first of it. A Dev FRD has none. */
export function rowsOfFeature(
  feature: Partial<Pick<Feature, 'rds' | 'plans'>> & Pick<FeatureSummary, 'type' | 'rd_progress' | 'plan_progress'>, bots: readonly SessionInfo[]
): Record<CardRow, RowOnCard | null> & { foot: SessionInfo[] } {
  if (feature.type === 'dev_frd') return { rds: null, plans: null, foot: [...bots] }
  const { rds, plans, foot } = botsOnCard(bots)
  const row = (count: Omit<RowOnCard, 'bots'>, own: SessionInfo[]): RowOnCard | null => (count.total > 0 || own.length > 0 ? { ...count, bots: own } : null)
  return { rds: row(countOf(feature.rds, feature.rd_progress), rds), plans: row(countOf(feature.plans, feature.plan_progress), plans), foot }
}

export function botsHere(count: number): string {
  return count === 1 ? '1 bot here' : `${count} bots here`
}

/** A bot can rest on a project for days after its update. */
export function isBeingUpdated(sessions: readonly SessionInfo[], project: string): boolean {
  return botsOn(sessions, { kind: 'project', project }).some(({ job, look }) => (job === 'knowledge' || job === 'index') && look === 'working')
}

/** Why an epic cannot be deleted now; null when nothing is in the way. */
export function whyNoDelete(sessions: readonly SessionInfo[], epic: string): string | null {
  return botsOn(sessions, { kind: 'epic', epic }).some((bot) => !isOver(bot)) ? 'End the bots on this epic first' : null
}

export interface BotForFeature {
  label: string
  /** Why it cannot be sent now. */
  reason: string | null
  request: { agentType: WorkflowName; attachment: SessionAttachment; intent: InitialIntent }
}

/** The jobs that a bot can be sent to do on a feature, with the requests of the feature's page. */
export function botsForFeature(
  epic: string,
  feature: Pick<Feature, 'slug' | 'type' | 'status' | 'plans' | 'factory_runs'>,
  runs?: readonly KnownRun[]
): BotForFeature[] {
  const attachment: SessionAttachment = { type: 'feature', ref: `${epic}/${feature.slug}` }
  const send = (agentType: WorkflowName, label: string, reason: string | null, taskSuffix: string): BotForFeature =>
    ({ label, reason, request: { agentType, attachment, intent: workflowIntent(agentType, taskSuffix) } })
  const hasPlan = feature.plans.some((plan) => !plan.executed && (feature.status === 'complete' || plan.status === 'complete'))
  const noFactory = hasRunThatGoesOn({ epic, feature, runs: runs ?? [] }) ? 'A run of it is not over yet'
    : hasPlan ? null : 'It has no finished plan that still has to run'
  // Also the one whose review asked for changes, which no button offers any more.
  const run = feature.type === 'dev_frd' ? undefined : (runToReview(feature) ?? executedHolds(feature)[0])
  const isRunHere = runs === undefined || runs.some(({ run_id }) => run_id === run?.run_id)
  const noReview = !run ? 'It has no run that waits for a review' : isRunHere ? null : FOLDER_GONE
  return [
    send('planner', 'Planner', null, ` feature: ${attachment.ref}`),
    send('factory', 'Factory', noFactory, ` run for feature: ${feature.slug} in epic: ${epic}`),
    send('review', 'Review', noReview, ` ${run?.run_id ?? ''}`)
  ]
}
