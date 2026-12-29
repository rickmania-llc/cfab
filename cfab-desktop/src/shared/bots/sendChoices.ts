// What can be chosen when a bot is sent: the jobs, the work that each can do, and the start that comes of it.

import type { WorkflowName, WorkRef } from '../ipc'
import type { Feature } from '../types/planning'
import type { FactoryRunSummary } from '../types/factory'
import { workflowIntent } from '../agentLaunch'
import { indexLaunchArgs } from '../projectIndexState'
import { JOB_NAMES } from './botText'
import { botsForFeature } from './botWork'
import { nextStep, workOfRun } from './nextStep'
import type { BotToStart, StepToStart } from './sendBot'
import { workChoices, type WorkChoice, type WorkSources } from './workChoice'

export interface SendChoice {
  agentType: WorkflowName | 'shell'
  name: string
}

const JOBS: readonly WorkflowName[] = ['planner', 'factory', 'review', 'knowledge', 'index']

export const SEND_CHOICES: readonly SendChoice[] = [
  ...JOBS.map((agentType) => ({ agentType, name: JOB_NAMES[agentType] })),
  { agentType: 'shell', name: 'Plain shell' }
]

/** Whether the job can also be started on nothing. */
export function canWorkOnNothing(job: WorkflowName): boolean {
  return job === 'planner' || job === 'knowledge'
}

function hasFinishedPlan({ status, plan_progress }: WorkSources['epics'][number]['features'][number]): boolean {
  return status === 'complete' || status === 'executed' || /^\s*0*[1-9]/.test(plan_progress ?? '')
}

/** The work in the store that a bot of this job can do. */
export function workForJob(job: WorkflowName, sources: WorkSources, runs: readonly FactoryRunSummary[]): WorkChoice[] {
  const built = new Set<string>(runs.flatMap((run) => {
    const work = workOfRun(run)
    return work ? [`${work.epic}/${work.feature}`] : []
  }))
  const features = new Map<string, WorkSources['epics'][number]['features'][number]>(sources.epics.flatMap(({ slug, features: all }) => all.map((feature) => [`${slug}/${feature.slug}`, feature] as const)))
  return workChoices(sources).filter(({ work }) => {
    if (work?.kind === 'project') return job === 'knowledge' || job === 'index'
    if (job === 'planner') return true
    if (work?.kind !== 'feature') return false
    const key = `${work.epic}/${work.feature}`
    const feature = features.get(key)
    if (!feature || feature.type === 'dev_frd') return false
    return job === 'factory' ? hasFinishedPlan(feature) : job === 'review' && built.has(key)
  })
}

export interface StartDeps {
  feature: (epic: string, slug: string) => Promise<Feature | null>
  runs: () => Promise<readonly FactoryRunSummary[]>
  project: (id: string) => Promise<{ resolvedPath: string | null; pathExists: boolean } | null>
}

/** The start of the job on the work. Throws with the reason when the work cannot be done now. */
export async function startOn({ feature: read, runs, project }: StartDeps, job: WorkflowName, work: WorkRef | null): Promise<BotToStart | StepToStart> {
  if (job === 'index') {
    if (work?.kind !== 'project') throw new Error('An index bot needs a project')
    const known = await project(work.project)
    return indexLaunchArgs(work.project, known?.resolvedPath ?? null, known?.pathExists ?? false)
  }
  const intent = workflowIntent(job)
  if (!work) return { agentType: job, intent }
  if (work.kind === 'project') return { agentType: job, intent, attachment: { type: 'project', ref: work.project } }
  if (work.kind === 'epic') return { agentType: job, intent, attachment: { type: 'epic', ref: work.epic } }
  if (work.kind === 'roadmap') {
    const ref = `${work.epic}/${work.roadmap}`
    return { agentType: job, intent: workflowIntent(job, ` roadmap ${ref}`), attachment: { type: 'roadmap', ref } }
  }
  const [feature, known] = await Promise.all([read(work.epic, work.feature), runs()])
  if (!feature) throw new Error('The feature could not be read')
  const facts = { epic: work.epic, feature, runs: known }
  const step = nextStep(facts)
  if (step?.job === job && !(step.job === 'review' && step.blocked)) return { step, facts, on: feature.name }
  const bot = botsForFeature(work.epic, feature, known).find(({ request }) => request.agentType === job)
  if (!bot || bot.reason) throw new Error(bot?.reason ?? 'This job cannot be done on a feature')
  return { ...bot.request, on: feature.name }
}
