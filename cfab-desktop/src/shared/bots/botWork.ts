// What a bot works on, as something that has a page.

import type { EntityRef } from '../entity'
import type { BotLink, InitialIntent, SessionAttachment, SessionInfo, WorkflowName } from '../ipc'
import type { Feature } from '../types/planning'
import { workflowIntent } from '../agentLaunch'
import { executedHolds } from '../reviewState'
import { byPlace, isOver } from './crew'
import { FOLDER_GONE, hasRunThatGoesOn, runToReview, type KnownRun } from './nextStep'

/** The page of the work; null for work of another store, which this app cannot show. */
export function entityOfLink(link: BotLink | undefined): EntityRef | null {
  if (!link?.here) return null
  const { kind, epic, feature, roadmap, project, runId } = link
  if (kind === 'run' && runId) return { entityType: 'run', ref: { run: runId } }
  if (kind === 'project' && project) return { entityType: 'project', ref: { project } }
  if (!epic) return null
  if (kind === 'feature' && feature) return { entityType: 'feature', ref: { epic, feature } }
  if (kind === 'roadmap' && roadmap) return { entityType: 'roadmap', ref: { epic, roadmap } }
  return kind === 'epic' ? { entityType: 'epic', ref: { epic } } : null
}

/** A run also names the session that works on it. */
export type Work =
  | { kind: 'epic'; epic: string }
  | { kind: 'feature'; epic: string; feature: string }
  | { kind: 'roadmap'; epic: string; roadmap: string }
  | { kind: 'project'; project: string }
  | { kind: 'run'; runId: string; sessionId: string | null }

function isOn({ id, link }: SessionInfo, work: Work): boolean {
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
