// What the desk of a bot has beside its terminal: the tabs, the document that belongs to its work, and the widths.

import type { BotJob, BotLink, BotStep, SessionInfo, TouchedFiles } from '../ipc'
import type { Feature } from '../types/planning'
import { latestSignOff } from '../reviewState'
import { isBot } from './crew'
import { dayAndTime } from './botText'

export type DeskTab = 'document' | 'run' | 'tests' | 'progress' | 'files' | 'earlier'

export const TAB_NAMES: Record<DeskTab, string> = {
  document: 'Document', run: 'Run', tests: 'Test results', progress: 'Progress', files: 'Files it touched', earlier: 'Earlier bots'
}

/** The line of a tab while its bot has no work that could fill it. */
export const NOTHING_YET: Record<DeskTab, string> = {
  document: 'It has no document yet.', run: 'It has no run yet.', tests: 'There are no test results yet.',
  progress: 'Nobody has counted yet.', files: 'It has touched no file yet.', earlier: 'It has no work yet.'
}

const FIRST: Record<BotJob, DeskTab> = { planner: 'document', knowledge: 'document', factory: 'run', review: 'tests', index: 'progress' }

type Bot = Pick<SessionInfo, 'job' | 'agentType' | 'link'>

export function firstTab(bot: Bot): DeskTab | null {
  if (!isBot(bot) || !bot.job) return null
  // A review of a project's backlog has no run, and so no test results.
  return bot.job === 'review' && bot.link?.kind === 'project' ? 'document' : FIRST[bot.job]
}

/** None for a shell and for a bot without a job, which have no side. */
export function deskTabs(bot: Bot, hasRuns: boolean): DeskTab[] {
  const first = firstTab(bot)
  if (!first) return []
  const hasTests = hasRuns && (bot.job === 'planner' || bot.job === 'factory')
  return [first, 'files', ...(hasTests ? ['tests' as const] : []), 'earlier']
}

/** The chosen tab as long as the bot has it: a bot with another job begins with that job's own. */
export function tabShown(tabs: readonly DeskTab[], chosen: { job: BotJob | null; tab: DeskTab } | null, job: BotJob | null): DeskTab | null {
  return chosen && chosen.job === job && tabs.includes(chosen.tab) ? chosen.tab : (tabs[0] ?? null)
}

/** A stored document with the time of its last change. */
export interface StoredDocument {
  slug: string
  at: number | null
}

export interface FeatureDocuments {
  frd: StoredDocument | null
  rd: StoredDocument | null
  plan: StoredDocument | null
}

export interface ShownDocument {
  kind: 'frd' | 'rd' | 'plan' | 'epic' | 'roadmap' | 'system' | 'integration' | 'overview' | 'none'
  slug: string
  /** What the bot writes, while that is not stored. */
  heading: string | null
}

type Written = 'frd' | 'rd' | 'plan'
const ORDER: readonly Written[] = ['frd', 'rd', 'plan']
const HEADINGS: Record<Written, string> = { frd: 'Writing the FRD', rd: 'Writing the RD', plan: 'Writing the plan' }
const WRITES: Readonly<Record<string, Written>> = {
  'create-feature': 'frd', 'refine-frd': 'frd', 'create-rd': 'rd', 'refine-rd': 'rd', 'create-plan': 'plan', 'refine-plan': 'plan'
}

const isWritten = (step: BotStep | null): step is Written => step === 'frd' || step === 'rd' || step === 'plan'

/** Below its last change the document that is written again is the old one. */
export function plannerDocument(
  { link, step, look, makingSince }: Pick<SessionInfo, 'link' | 'step' | 'look' | 'makingSince'>, documents: FeatureDocuments
): ShownDocument | null {
  if (!link?.here) return null
  if (!link.feature) return link.roadmap ? { kind: 'roadmap', slug: link.roadmap, heading: null } : link.epic ? { kind: 'epic', slug: link.epic, heading: null } : null
  const of = (kind: Written, heading: string | null = null): ShownDocument => ({ kind, slug: documents[kind]?.slug ?? '', heading })
  const latestBefore = (end: number): Written | undefined => [...ORDER.slice(0, end)].reverse().find((kind) => documents[kind])
  if ((look === 'working' || look === 'waiting') && isWritten(step)) {
    const own = documents[step]
    if (!own) {
      const source = latestBefore(ORDER.indexOf(step))
      return source ? of(source, HEADINGS[step]) : { kind: 'none', slug: '', heading: HEADINGS[step] }
    }
    return of(step, makingSince !== undefined && (own.at ?? 0) <= makingSince ? HEADINGS[step] : null)
  }
  const last = [...(link.did ?? [])].reverse().flatMap((verb) => (Object.hasOwn(WRITES, verb) ? [WRITES[verb]] : [])).find((kind) => documents[kind])
  const shown = last ?? latestBefore(ORDER.length)
  return shown ? of(shown) : null
}

/** A document of a project's knowledge with the time of its last change. */
export interface ChangedKnowledge {
  kind: 'system' | 'integration'
  slug: string
  at: number
}

/** What it changed last since it started, by the kinds of thing its verbs name; else the project's overview. */
export function knowledgeDocument({ link, spawnedAt }: Pick<SessionInfo, 'link' | 'spawnedAt'>, changed: readonly ChangedKnowledge[]): ShownDocument | null {
  if (!link?.here || !link.project) return null
  const did = link.did ?? []
  const [last] = changed.filter(({ kind, at }) => at >= spawnedAt && did.some((verb) => verb.startsWith(`${kind} `))).sort((one, other) => other.at - one.at)
  return last ? { kind: last.kind, slug: last.slug, heading: null } : { kind: 'overview', slug: link.project, heading: null }
}

export interface StripStep {
  key: Extract<BotStep, 'frd' | 'rd' | 'plan' | 'factory' | 'review'>
  name: string
  state: 'done' | 'current' | 'to-come'
  hasFace: boolean
}

const STRIP: readonly Pick<StripStep, 'key' | 'name'>[] = [
  { key: 'frd', name: 'FRD' }, { key: 'rd', name: 'RD' }, { key: 'plan', name: 'Plan' }, { key: 'factory', name: 'Factory' }, { key: 'review', name: 'Review' }
]

export function hasStrip(link: BotLink | undefined): boolean {
  return link?.here === true && link.epic !== undefined && link.feature !== undefined
}

/** The steps of the bot's feature, by what is stored; null for work that has no such steps. */
export function stripOf({ link, step }: Pick<SessionInfo, 'link' | 'step'>, feature: Pick<Feature, 'frd_content' | 'rds' | 'plans' | 'factory_runs' | 'status'> | undefined): StripStep[] | null {
  if (!hasStrip(link) || !feature) return null
  const isComplete = ({ status }: { status: string }): boolean => status === 'complete'
  const isExecuted = feature.status === 'executed'
  const isDone: Record<StripStep['key'], boolean> = {
    frd: feature.frd_content.trim() !== '',
    rd: feature.rds.some(isComplete),
    plan: feature.plans.some(isComplete),
    factory: isExecuted || feature.factory_runs.some(({ status }) => status.startsWith('completed')),
    review: isExecuted || feature.factory_runs.some((run) => latestSignOff(run)?.outcome === 'approved')
  }
  const current = STRIP.find(({ key }) => key === step)?.key ?? STRIP.find(({ key }) => !isDone[key])?.key
  return STRIP.map(({ key, name }) => ({ key, name, state: key === current ? 'current' : isDone[key] ? 'done' : 'to-come', hasFace: key === step }))
}

const FIRST_SHARE = 0.46
export const LEAST_SIDE = 320
export const LEAST_TERMINAL = 480

/** What a user chose for the desk; it holds for every bot. */
export interface DeskChoice {
  /** Null before the first drag. */
  width: number | null
  isHidden: boolean
}

export function deskChoiceFrom(text: string | null): DeskChoice {
  try {
    const { width, isHidden } = JSON.parse(text ?? '') as Record<string, unknown>
    return { width: typeof width === 'number' && Number.isFinite(width) && width > 0 ? width : null, isHidden: isHidden === true }
  } catch {
    return { width: null, isHidden: false }
  }
}

export interface DeskLayout {
  /** Whether both have room beside each other. */
  fits: boolean
  terminal: number
  /** Nothing while the side is hidden or has no room. */
  side: number
}

/** The width that a side of *wanted* pixels gets in *total*, where both have room. */
export function sideWidth(total: number, wanted: number | null): number {
  return Math.round(Math.min(total - LEAST_TERMINAL, Math.max(LEAST_SIDE, wanted ?? total * FIRST_SHARE)))
}

export function deskLayout(total: number, { width, isHidden }: DeskChoice): DeskLayout {
  const fits = total >= LEAST_SIDE + LEAST_TERMINAL
  const side = fits && !isHidden ? sideWidth(total, width) : 0
  return { fits, side, terminal: total - side }
}

export const FILES_UNKNOWN = 'This bot was started before CFAB could see this. Reopen it to get the list.'
const FILES_OF_APP = 'CFAB cannot see the files of a bot that ends with the app.'

/** Why there is no list, or null when there can be one. */
export function whyNoFiles({ isFollowed, hold }: Pick<SessionInfo, 'isFollowed' | 'hold'>): string | null {
  return isFollowed ? null : hold === 'app' ? FILES_OF_APP : FILES_UNKNOWN
}

export function filesHeading(since: number, now: number, timeZone: string): string {
  return `Since it was started ${dayAndTime(since, now, timeZone).replace(', ', ' at ')}`
}

export interface FileRow {
  path: string
  count: number
  /** Where it can be opened; null for a file outside every known project. */
  open: { root: string; relPath: string; project: string } | null
}

/** The latest first. */
export function fileRows({ files }: TouchedFiles, projects: readonly { id: string; path: string }[]): FileRow[] {
  const roots = projects.filter(({ path }) => path.startsWith('/')).map(({ id, path }) => ({ id, root: path.replace(/\/+$/, '') })).sort((one, other) => other.root.length - one.root.length)
  return [...files].reverse().map(({ path, count }) => {
    const found = roots.find(({ root }) => path.startsWith(`${root}/`))
    return { path, count, open: found && !path.split('/').includes('..') ? { root: found.root, relPath: path.slice(found.root.length + 1), project: found.id } : null }
  })
}

export interface IndexParts {
  bar: { value: number; max: number } | null
  counts: { name: string; text: string }[]
  finished: string[]
  failure: string | null
}

export function indexParts(index: SessionInfo['index']): IndexParts {
  if (!index) return { bar: null, counts: [], finished: [], failure: null }
  const { mapped, total, reason, units, files, finished = [] } = index
  const counts = total === 0 ? [] : [
    ...(total === null ? [] : [{ name: 'Folders', text: `${mapped} of ${total}` }]),
    ...(units ? [{ name: 'Units', text: `${units.done} of ${units.total}` }] : []),
    ...(files === undefined ? [] : [{ name: 'Files', text: String(files) }])
  ]
  return { bar: total ? { value: Math.min(mapped, total), max: total } : null, counts, finished, failure: reason }
}
