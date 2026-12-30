// What a run did to a backlog, and what a feature is to fix.

import type { BacklogTrail, TrailRow } from '../backlogShapes'
import { itemOf } from './backlogIds'
import { counted, resultText } from './backlogText'

export interface TrailLine {
  row: TrailRow
  /** The item's number, after its project where a page has items of several. */
  number: string
  did: string
}

export interface TrailSection {
  key: 'planned' | 'filed' | 'seen'
  title: string
  text: string
  lines: TrailLine[]
}

const short = (commit: string): string => commit.slice(0, 8)

function didText({ did, commit, why, result, finding, times }: TrailRow): string {
  switch (did) {
    case 'fixed': return commit ? `Fixed in ${short(commit)}` : 'Fixed'
    case 'not_confirmed': return why ? `Not confirmed: ${why}` : 'Not confirmed'
    case 'planned': return result ? `Checked: ${resultText(result)}` : 'Not checked yet'
    case 'filed': return finding ? `Filed from ${finding}` : 'Filed'
    case 'seen': return `Seen again${finding ? ` as ${finding}` : ''}${times ? `, ${counted(times, 'time')} now` : ''}`
    default: return did.replaceAll('_', ' ')
  }
}

function plannedText(rows: readonly TrailRow[]): string {
  const number = (did: string): number => rows.filter((row) => row.did === did).length
  if (number('planned') > 0) return 'The review decides about these'
  return [[number('fixed'), 'fixed'], [number('not_confirmed'), 'open again']].filter(([count]) => count !== 0).map((part) => part.join(' ')).join(', ')
}

export function trailCount({ planned, filed, seen }: BacklogTrail): number {
  return new Set([...planned, ...filed, ...seen].map(({ item }) => item)).size
}

/** The sections that have rows. */
export function trailSections(trail: BacklogTrail): TrailSection[] {
  const all = [...trail.planned, ...trail.filed, ...trail.seen]
  const isMixed = new Set(all.map(({ item }) => itemOf(item)?.project)).size > 1
  const lines = (rows: readonly TrailRow[]): TrailLine[] => rows.map((row) => {
    const name = itemOf(row.item)
    return { row, number: name ? `${isMixed ? `${name.project} ` : ''}${name.number}` : row.item, did: didText(row) }
  })
  const sections: TrailSection[] = [
    { key: 'planned', title: 'Planned in this run', text: plannedText(trail.planned), lines: lines(trail.planned) },
    { key: 'filed', title: 'New in the backlog', text: 'found in code this run did not change', lines: lines(trail.filed) },
    { key: 'seen', title: 'Seen before', text: 'no new item, one more sighting', lines: lines(trail.seen) }
  ]
  return sections.filter((section) => section.lines.length > 0)
}

export const NOTHING_IN_RUN = 'This run neither fixed nor found an item of a backlog.'

const WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve']

/** The sentence above a feature's items. */
export function featureItemsText(rows: readonly TrailRow[]): string {
  const projects = [...new Set(rows.map(({ item }) => itemOf(item)?.project ?? item))]
  const count = `${WORDS[rows.length] ?? rows.length} ${rows.length === 1 ? 'item' : 'items'} of ${projects.join(' and ')}`
  if (!rows.some(({ state }) => state === 'planned')) return `This feature had ${count}.`
  return `This feature fixes ${count}. When its run is approved, ${rows.length === 1 ? 'it is closed if it was fixed' : 'the ones it fixed are closed'}.`
}

export function canTakeOut({ state, did }: TrailRow): boolean {
  return state === 'planned' && did === 'planned'
}

export type FeatureTab = 'frd' | 'rds' | 'plans' | 'quests' | 'reports' | 'backlog'

/** A saved tab that is hidden now falls back to the default. *items* is missing until the backlog was read. */
export function featureTab(saved: FeatureTab | null, has: { plans: number; quests: number; reports: number; items: number | undefined }): FeatureTab {
  const first = has.plans > 0 ? 'plans' : 'frd'
  const isHidden = (saved === 'quests' && has.quests === 0) || (saved === 'reports' && has.reports === 0) || (saved === 'backlog' && has.items === 0)
  return saved === null || isHidden ? first : saved
}
