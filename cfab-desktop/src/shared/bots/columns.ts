// The Floor: every feature in the column of its stored state, and every bot in one place on it.

import type { SessionInfo } from '../ipc'
import type { Feature } from '../types/planning'
import { hasReviewFields, latestRunForPlan, latestSignOff, reviewStateLabel, reviewStateOf } from '../reviewState'
import { reviewFits, searchBots } from './botSearch'
import { botOfJob, duration, needInBar } from './botText'
import { byPlace, isBot } from './crew'
import { hasRunThatGoesOn, type KnownRun, type NextStep, type StepFacts } from './nextStep'

export type FloorColumn = 'idea' | 'rd' | 'plan' | 'factory' | 'review' | 'done'

export const FLOOR_COLUMNS: readonly { key: FloorColumn; name: string }[] = [
  { key: 'idea', name: 'Idea' }, { key: 'rd', name: 'RD' }, { key: 'plan', name: 'Plan' },
  { key: 'factory', name: 'Factory' }, { key: 'review', name: 'Review' }, { key: 'done', name: 'Done' }
]

type Facts = Pick<StepFacts, 'epic' | 'runs'> & { feature: Pick<Feature, 'slug' | 'status' | 'rds' | 'plans' | 'factory_runs'> }

const isComplete = ({ status }: { status: string }): boolean => status === 'complete'

/** The latest run of a plan that nobody has approved. Runs from before there were reviews are none. */
function unapproved({ plans, factory_runs }: Facts['feature']): Feature['factory_runs'][number] | undefined {
  return plans.map(({ slug }) => latestRunForPlan(factory_runs, slug))
    .find((run) => run !== null && hasReviewFields(run) && latestSignOff(run)?.outcome !== 'approved') ?? undefined
}

/** What a bot does at the moment is not asked. A feature stays executed while a new run of it waits for its review. */
export function columnOf(facts: Facts): FloorColumn {
  const { feature } = facts
  if (hasRunThatGoesOn(facts)) return 'factory'
  if (unapproved(feature)) return 'review'
  if (feature.status === 'executed') return 'done'
  if (feature.plans.some(isComplete)) return 'plan'
  return feature.rds.some(isComplete) ? 'rd' : 'idea'
}

export interface FloorFeature {
  epic: string
  /** With only the beginning of its FRD: the Floor shows hundreds of them. */
  feature: Feature
  column: FloorColumn
  next: NextStep | null
  /** Of this feature, those the factory still has a folder for. */
  runs: KnownRun[]
  /** When it last changed. */
  changed: number
  planFinished: number | null
  /** The run that goes on. */
  run: { done: number; total: number; paused: boolean } | null
}

export interface FloorEpic {
  slug: string
  name: string
  changed: number
}

export interface FloorData {
  /** The ones that are not archived. */
  epics: FloorEpic[]
  features: FloorFeature[]
}

const building = ({ done, total }: { done: number; total: number }): string => (total > 0 ? `Building, ${done} of ${total}` : 'Building')

export function stateLine({ column, feature, planFinished, run }: FloorFeature, now: number): string {
  switch (column) {
    case 'factory': return !run ? 'Building' : run.paused ? 'Its run is paused' : building(run)
    case 'review': {
      const waiting = unapproved(feature)
      if (waiting && latestSignOff(waiting)) return reviewStateLabel(reviewStateOf(waiting))
      return waiting?.status === 'failed' ? 'Run failed' : waiting?.status === 'cancelled' ? 'Run cancelled' : 'Run finished'
    }
    case 'done': return 'Executed'
    case 'plan': return planFinished === null ? 'Plan finished' : `Plan finished ${duration(now - planFinished)} ago`
    case 'rd': return 'RD finished'
    case 'idea': return feature.frd_content.trim() === '' ? 'No FRD yet' : 'FRD ready'
  }
}

/** What a bot does or needs; null while it only rests. */
export function botLine({ need, look, job, run, doing }: Pick<SessionInfo, 'need' | 'look' | 'job' | 'run' | 'doing'>): string | null {
  if (need === 'permission') return 'Needs permission'
  if (need === 'question' || need === 'stopped-turn') return 'Waiting for you'
  if (need) return needInBar(need)
  if (look !== 'working') return null
  return job === 'factory' && run && run.total > 0 ? building(run) : doing || 'Working'
}

/** The bots stand with those that need the user first, so the first that has something to say is the right one. */
export function cardLine(entry: FloorFeature, bots: readonly SessionInfo[], now: number): string {
  return bots.map(botLine).find((line) => line !== null) ?? stateLine(entry, now)
}

export interface FloorCard {
  entry: FloorFeature
  bots: SessionInfo[]
}

export interface FloorRow {
  epic: FloorEpic
  columns: Record<FloorColumn, FloorCard[]>
  /** How many more are done, such as `+12 more`. */
  more: string | null
}

export interface FloorView {
  rows: FloorRow[]
  /** The line for the epics that are finished; null without one. */
  finished: string | null
  /** The bots of each project. */
  knowledge: { project: string; bots: SessionInfo[] }[]
  elsewhere: SessionInfo[]
  notConnected: SessionInfo[]
}

const DONE_SHOWN = 3

const needsFirst = (one: SessionInfo, other: SessionInfo): number => Number(one.need === null) - Number(other.need === null) || byPlace(one, other)
const keyOf = (epic: string, feature: string): string => `${epic}/${feature}`

function featureKey({ link, run }: SessionInfo): string | null {
  if (link?.here && link.epic && link.feature) return keyOf(link.epic, link.feature)
  return !link && run?.epic && run.feature ? keyOf(run.epic, run.feature) : null
}

const projectOf = ({ job, link }: SessionInfo): string | null => ((job === 'knowledge' || job === 'index') && link?.here && link.project ? link.project : null)

function grouped<Item>(items: readonly Item[], keyFor: (item: Item) => string | null): Map<string, Item[]> {
  const groups = new Map<string, Item[]>()
  for (const item of items) {
    const key = keyFor(item)
    if (key !== null) groups.set(key, [...(groups.get(key) ?? []), item])
  }
  return groups
}

export function floorOf({ epics, features }: FloorData, sessions: readonly SessionInfo[], query: string, showsFinished: boolean): FloorView {
  const all = sessions.filter((session) => isBot(session) && session.look !== 'ended')
  const connected = all.filter(({ look }) => look !== 'not-connected').sort(needsFirst)
  const isSearching = query.trim() !== ''
  const found = new Set(searchBots(all, query))
  const byFeature = grouped(connected, featureKey)
  const withBot = new Set(connected.filter(({ link }) => link?.here).map(({ link }) => link?.epic))
  const ofEpic = grouped(features, ({ epic }) => epic)
  const placed = new Set<SessionInfo>()

  const chosen = epics.map((epic) => {
    const own = ofEpic.get(epic.slug) ?? []
    const isFinished = own.length > 0 && own.every(({ column }) => column === 'done') && !withBot.has(epic.slug)
    const fits = ({ epic: slug, feature }: FloorFeature): boolean => !isSearching || reviewFits({ name: feature.name, epic: `${epic.name} ${slug}`, feature: feature.slug }, query)
      || (byFeature.get(keyOf(slug, feature.slug)) ?? []).some((bot) => found.has(bot))
    return { epic, isFinished, own: own.filter(fits), changed: Math.max(epic.changed, ...own.map(({ changed }) => changed)) }
  }).filter(({ own }) => !isSearching || own.length > 0)
  const folded = isSearching ? [] : chosen.filter(({ isFinished }) => isFinished)

  const rows = chosen.filter(({ isFinished }) => !isFinished || isSearching || showsFinished)
    .sort((one, other) => Number(withBot.has(other.epic.slug)) - Number(withBot.has(one.epic.slug)) || other.changed - one.changed)
    .map(({ epic, own }): FloorRow => {
      const latest = [...own].sort((one, other) => other.changed - one.changed)
      const count = latest.filter(({ column }) => column === 'done').length
      const cards = (column: FloorColumn): FloorCard[] => latest.filter((entry) => entry.column === column).slice(0, column === 'done' ? DONE_SHOWN : undefined)
        .map((entry) => {
          const bots = byFeature.get(keyOf(entry.epic, entry.feature.slug)) ?? []
          for (const bot of bots) placed.add(bot)
          return { entry, bots }
        })
      const columns = Object.fromEntries(FLOOR_COLUMNS.map(({ key }) => [key, cards(key)])) as Record<FloorColumn, FloorCard[]>
      return { epic, columns, more: count > DONE_SHOWN ? `+${count - DONE_SHOWN} more` : null }
    })

  const left = connected.filter((bot) => !placed.has(bot) && found.has(bot))
  const knowledge = grouped(left, projectOf)
  return {
    rows,
    finished: folded.length === 0 || showsFinished ? null : folded.length === 1 ? '1 epic is finished. Show it' : `${folded.length} epics are finished. Show them`,
    knowledge: [...knowledge].map(([project, bots]) => ({ project, bots })),
    elsewhere: left.filter((bot) => projectOf(bot) === null),
    notConnected: all.filter((bot) => bot.look === 'not-connected' && found.has(bot)).sort(byPlace)
  }
}

export function notConnectedLine(bots: readonly Pick<SessionInfo, 'job'>[]): string {
  return bots.length === 1 ? `1 ${botOfJob(bots[0].job)} is not connected, because it was started without the helper.`
    : `${bots.length} bots are not connected, because they were started without the helper.`
}

/** What did not change stays the same object, so that only the cards of what changed are drawn again. */
export function keepUnchanged(before: FloorData | null, now: FloorData): FloorData {
  if (!before) return now
  const keep = <Item>(old: readonly Item[], next: readonly Item[], keyFor: (item: Item) => string): Item[] => {
    const known = new Map(old.map((item) => [keyFor(item), item]))
    return next.map((item) => {
      const kept = known.get(keyFor(item))
      return kept && JSON.stringify(kept) === JSON.stringify(item) ? kept : item
    })
  }
  return { epics: keep(before.epics, now.epics, ({ slug }) => slug), features: keep(before.features, now.features, ({ epic, feature }) => keyOf(epic, feature.slug)) }
}

/** The bots at a node of the planning graph. Those on what has no node of its own stand at the epic. */
export function botsOnNode(sessions: readonly SessionInfo[], { kind, epicSlug, slug }: { kind: 'epic' | 'quest' | 'feature'; epicSlug: string; slug: string }): SessionInfo[] {
  if (kind === 'quest') return []
  return sessions.filter((bot) => isBot(bot) && bot.look !== 'ended' && bot.link?.here && bot.link.epic === epicSlug
    && (kind === 'feature' ? bot.link.feature === slug : !bot.link.feature)).sort(needsFirst)
}
