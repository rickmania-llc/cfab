// The words of a backlog's pages.

import {
  hasProblem, type BacklogCheck, type BacklogHistory, type BacklogItem, type BacklogRead, type BacklogRow, type BacklogSighting, type ProjectCounts
} from '../backlogShapes'
import type { CliResult } from '../types/cli'
import { capital, placeText } from './backlogRows'
import { IMPACTS } from './backlogView'
import type { Pair } from './sameProblem'

export const NEEDS_NEWER = 'This needs a newer CFAB'

const DAY = 24 * 60 * 60 * 1000

/** Whole days between two dates of the user's own calendar, or null for a time that cannot be read. */
function daysSince(at: string | null | undefined, now: Date): number | null {
  const then = new Date(at ?? '')
  if (Number.isNaN(then.getTime())) return null
  const dayOf = (date: Date): number => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate())
  return Math.max(0, Math.round((dayOf(now) - dayOf(then)) / DAY))
}

export function ageText(at: string | null, now: Date): string {
  const days = daysSince(at, now)
  if (days === null) return ''
  return days === 0 ? 'today' : `${days} d`
}

export function agoText(at: string | null | undefined, now: Date): string {
  const age = ageText(at ?? null, now)
  return age === '' || age === 'today' ? age : `${age} ago`
}

export function dayText(at: string | null, now: Date): string {
  const days = daysSince(at, now)
  if (days === null || at === null) return ''
  if (days === 0) return 'today'
  const then = new Date(at)
  return then.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', ...(then.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }) })
}

export function counted(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`
}

const times = (count: number): string => (count === 1 ? 'once' : count === 2 ? 'twice' : `${count} times`)

export function checkedText(check: BacklogCheck | null, now: Date): string {
  return check ? agoText(check.at, now) || 'checked' : 'never'
}

const RESULTS: Record<string, string> = {
  still_there: 'still there', moved: 'still there, at another place', gone: 'gone', impact_changed: 'still there, with another impact', unclear: 'not clear'
}

export function resultText(result: string): string {
  return RESULTS[result] ?? result.replaceAll('_', ' ')
}

export interface RowWords {
  /** For the screen reader. */
  name: string
  type: string
  /** Set when nobody is sure of the type. */
  unsure: string | null
  impact: string
  state: string
  isOpenAgain: boolean
  place: string | null
  maybe: string | null
  seen: string
  age: string
  checked: string
}

/** *partners* are the numbers that the row may be the same as. */
export function rowWords(row: BacklogRow, partners: readonly number[], now: Date): RowWords {
  const [impact, state] = [capital(row.impact), capital(row.state)]
  return {
    name: `Item ${row.number}, ${impact}, ${state}, ${row.title}`, type: capital(row.type), unsure: row.type_sure ? null : 'Nobody has checked this type',
    impact, state, isOpenAgain: row.reopened && row.state === 'open', place: placeText(row.place),
    maybe: partners.length > 0 ? `maybe the same as ${partners.join(', ')}` : null,
    seen: `${row.sighting_count}×`, age: ageText(row.created_at, now), checked: checkedText(row.last_check, now)
  }
}

export function filedText(row: BacklogRow, now: Date): string {
  const age = ageText(row.created_at, now)
  const when = age === '' || age === 'today' ? `Filed ${age}`.trim() : `Filed ${counted(Number.parseInt(age, 10), 'day')} ago`
  return `${when}, seen ${times(row.sighting_count)}`
}

export function pairText([one, other]: Pair): string {
  return `Items ${one.number} and ${other.number} may be the same problem.`
}

/** The line above the table for the decision at *at*, or null when nothing waits. */
export function decisionLine(texts: readonly string[], at = 0): { lead: string; text: string } | null {
  if (texts.length === 0) return null
  return { lead: `${counted(texts.length, 'decision')} for you.`, text: texts[at % texts.length] }
}

/** What is read aloud when more waits for the user than before; *before* is null while the page opens. */
export function newDecisionsText(before: number | null, now: number): string | null {
  return before !== null && now > before ? `${counted(now, 'decision')} for you` : null
}

/** Where a sighting comes from; a run is named apart, so that it can be a link. */
export interface SourceWords {
  run: { id: string; label: string } | null
  text: string
}

export function sourceWords({ source, how }: BacklogSighting): SourceWords {
  if (source.kind === 'run' && source.run_id) {
    const label = source.feature ? `Run ${source.run_id} of ${source.feature}` : `Run ${source.run_id}`
    return { run: { id: source.run_id, label }, text: `, ${how === 'filed' ? 'filed' : 'seen again'}${source.finding ? ` as ${source.finding}` : ''}` }
  }
  if (source.kind === 'review') return { run: null, text: `Review${source.feature ? ` of ${source.feature}` : ''}${source.finding ? `, as ${source.finding}` : ''}` }
  if (source.kind === 'roadmap') return { run: null, text: `Roadmap ${source.roadmap ?? ''}${source.item ? `, item ${source.item}` : ''}`.trim() }
  if (!source.name) return { run: null, text: 'By hand' }
  return { run: null, text: `List from ${source.name}${source.their_number === null ? '' : `, their number ${source.their_number}`}` }
}

const BY: Record<string, string> = { user: 'by hand', factory: 'by the factory', review: 'by the review', desktop: 'in the app' }

/** `type=bug, impact=high, title` of the CLI in words. */
function changeText(note: string | null): string {
  const parts = (note ?? '').split(', ').filter(Boolean).map((part) => {
    const [key, value] = part.split('=')
    if (value) return `${capital(key)} set to ${value}`
    return key === 'maybe_same_as' ? 'Said to be different from the other item' : `${capital(key.replace('place.', '').replaceAll('_', ' '))} changed`
  })
  return parts.join(', ') || 'Changed'
}

const short = (commit: string): string => (commit.length > 12 ? commit.slice(0, 8) : commit)

/** The commit of a closing stands in the item while it is closed, and else at the entry that opened it again. */
function closingCommits(item: BacklogItem): Map<BacklogHistory, string> {
  const commits = new Map<BacklogHistory, string>()
  let resolution = item.resolution
  for (const entry of [...item.history].reverse()) {
    if (entry.action === 'reopened') resolution = entry.prior_resolution
    else if (entry.action === 'closed') {
      if (resolution?.commit) commits.set(entry, resolution.commit)
      resolution = null
    }
  }
  return commits
}

export interface HistoryLine {
  at: string | null
  text: string
  note: string | null
}

export function historyLines(item: BacklogItem): HistoryLine[] {
  const commits = closingCommits(item)
  return [...item.history].reverse().map((entry) => {
    const { action, note } = entry
    const by = entry.by ? ` ${BY[entry.by] ?? `by ${entry.by}`}` : ''
    const line = (text: string, rest: string | null = note): HistoryLine => ({ at: entry.at, text, note: rest || null })
    switch (action) {
      case 'filed': return line(`Filed${by}`)
      case 'seen': return line(`Seen again${by}`)
      case 'changed': return line(`${changeText(note)}${by}`, null)
      case 'planned': return line(note ? `Planned for ${note}` : 'Planned', null)
      case 'closed': return line(commits.has(entry) ? `Fixed in ${short(commits.get(entry) ?? '')}` : `Closed as fixed${by}`)
      case 'dismissed': return line(`Dismissed${by}`)
      case 'reopened': return line(`Opened again${by}`)
      case 'checked': return RESULTS[note ?? ''] ? line(`Checked${by}: ${resultText(note ?? '')}`, null) : line(`Checked${by}`)
      case 'merged': return line(note?.startsWith('into ') ? `Joined ${note.replace('into ', 'into item ')}` : `Took in ${(note ?? '').replace('from ', 'item ')}`, null)
      case 'unmerged': return line('Taken apart again', null)
      default: return line(`Changed${by}`)
    }
  })
}

export interface FeatureSection {
  text: string
  link: { epic: string; feature: string } | null
  canPutBack: boolean
}

export function featureSection({ plan, resolution, feature_missing: isGone }: BacklogItem): FeatureSection | null {
  if (isGone) return { text: 'Its feature is gone', link: null, canPutBack: true }
  const feature = plan ?? resolution?.feature
  return feature ? { text: `${feature.epic}/${feature.feature}`, link: feature, canPutBack: false } : null
}

export interface WhereSection {
  place: string | null
  isLink: boolean
  notice: string | null
  lines: { number: number; text: string; isPlace: boolean }[]
}

/** The place with one line before and after. *file* is null until it was read; *status* is the CLI's word on the change. */
export function whereSection(place: BacklogItem['place'], file: { exists: boolean; content: string } | null, status: string | null): WhereSection {
  const text = placeText(place)
  if (!place?.path) return { place: null, isLink: false, notice: null, lines: [] }
  if (file && !file.exists) return { place: text, isLink: false, notice: 'The file is not there any more', lines: [] }
  const all = file && place.line !== null ? file.content.split(/\r?\n/) : []
  const line = place.line ?? 0
  const lines = [line - 1, line, line + 1].filter((number) => number >= 1 && number <= all.length && line <= all.length)
    .map((number) => ({ number, text: all[number - 1], isPlace: number === line }))
  const isOther = status === 'changed' || status === 'moved' || status === 'gone'
  return { place: text, isLink: file !== null, notice: isOther ? 'The file changed since the last check' : null, lines }
}

/** The words that the user picked, then their own. */
export const DISMISS_REASONS = ['It works as intended', 'Not worth fixing', 'Not a real problem', 'Something else'] as const

export function dismissReason(chosen: string, text: string): string | null {
  const words = text.trim()
  if (chosen === 'Something else' && !words) return null
  return words ? `${chosen}. ${words}` : chosen
}

export type AddOutcome =
  | { kind: 'filed'; item: string; text: string }
  | { kind: 'known'; item: string; text: string }
  | { kind: 'refused'; text: string }

/** What became of a problem that was added by hand. */
export function addOutcome(result: CliResult): AddOutcome {
  if (!result.ok) return { kind: 'refused', text: result.message ?? 'It could not be added.' }
  const summary = (result.extra?.backlog ?? {}) as Record<string, unknown>
  const first = (key: string): string | null => {
    const [entry] = Array.isArray(summary[key]) ? (summary[key] as unknown[]) : []
    if (typeof entry === 'string') return entry
    const item = (entry as { item?: unknown } | undefined)?.item
    return typeof item === 'string' ? item : null
  }
  const filed = first('filed')
  if (filed) return { kind: 'filed', item: filed, text: `Filed as ${filed}` }
  const known = first('still_dismissed') ?? first('reopened') ?? first('seen_again')
  if (known) return { kind: 'known', item: known, text: `This is known already: ${known}. It was noted there that it was seen again.` }
  return { kind: 'refused', text: typeof summary.problem === 'string' ? summary.problem : 'It could not be added.' }
}

export interface CardWords {
  text: string | null
  pills: { impact: string; text: string }[]
  tooltip: string | null
}

/** The counts of a project on its card. No number is shown for a backlog that cannot be read. */
export function cardWords(counts: ProjectCounts | undefined): CardWords {
  if (!counts) return { text: null, pills: [], tooltip: null }
  if (hasProblem(counts)) return { text: null, pills: [], tooltip: counts.problem }
  if (counts.all === 0) return { text: 'Backlog is empty', pills: [], tooltip: null }
  const pills = IMPACTS.slice(0, 2).filter((impact) => counts.open_by_impact[impact] > 0)
    .map((impact) => ({ impact, text: `${capital(impact)} ${counts.open_by_impact[impact]}` }))
  return { text: `${counts.open} open`, pills, tooltip: null }
}

/** The number at a project's name; null when nothing is open or known. */
export function rowNumber(counts: ProjectCounts | undefined): { count: number; isBad: boolean; label: string } | null {
  if (!counts || hasProblem(counts) || counts.open === 0) return null
  const bad = counts.open_by_impact.critical + counts.open_by_impact.high
  return { count: counts.open, isBad: bad > 0, label: `${counted(counts.open, 'open item')}${bad > 0 ? `, ${bad} critical or high` : ''}` }
}

/** The name of a project's tab. A number that is not known is not said. */
export function backlogTabLabel(all: readonly ProjectCounts[] | undefined, project: string): string {
  const counts = all?.find((each) => each.project_id === project)
  if (!all || (counts && hasProblem(counts))) return 'Backlog'
  return `Backlog, ${rowNumber(counts)?.label ?? counted(0, 'open item')}`
}

/** The text of the dot at a project, or null when nothing waits for the user. */
export function decisionDot(counts: ProjectCounts | undefined): string | null {
  if (!counts || hasProblem(counts)) return null
  const waiting = counts.maybe_pairs + counts.proposals.filter(({ state }) => state === 'ready').length
  return waiting > 0 ? counted(waiting, 'decision') : null
}

/** What stands in the tab instead of the backlog, or null when it can be shown. A project without a backlog is an empty one. */
export function tabNotice<T>(read: BacklogRead<T> | undefined): string | null {
  if (!read || read.state === 'ok') return null
  return read.state === 'unavailable' ? NEEDS_NEWER : read.message
}

/** An item leaves its feature by being opened again, with a note that says which one it was. */
export function takeOutCall(item: string, feature: string): { items: string[]; note: string } {
  return { items: [item], note: `Taken out of ${feature}` }
}
