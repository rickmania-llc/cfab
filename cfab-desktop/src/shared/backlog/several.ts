// What is done with several items at once: the bar above the table, planning them, and writing them as Markdown.

import type { BacklogChanges, BacklogRow } from '../backlogShapes'
import type { CliMutateArgsMap, CliResult } from '../types/cli'
import type { EpicSummary } from '../types/planning'
import type { BacklogAction } from './backlogActions'
import { counted } from './backlogText'

export function selectionText(marks: readonly string[], shown: readonly BacklogRow[]): string | null {
  if (marks.length === 0) return null
  const names = new Set(shown.map(({ item }) => item))
  const hidden = marks.filter((item) => !names.has(item)).length
  return `${marks.length} selected${hidden > 0 ? `, ${hidden} not shown` : ''}`
}

export interface PlanContent {
  toPlan: { row: BacklogRow; notice: string | null }[]
  leftOut: { row: BacklogRow; why: string }[]
}

const WHY_NOT: Record<string, string> = { fixed: 'It is fixed', dismissed: 'It is dismissed' }
const whyNotOpen = ({ state, plan }: BacklogRow): string => (plan ? `It is planned for ${plan.epic}/${plan.feature}` : WHY_NOT[state] ?? 'It is not open')

/** The CLI plans only open items. *changes* is missing while git is asked, or where the project is not on this computer. */
export function planContent(rows: readonly BacklogRow[], marks: readonly string[], changes: BacklogChanges | undefined): PlanContent {
  const marked = rows.filter(({ item }) => marks.includes(item))
  const statusOf = new Map(changes?.items.map(({ item, status }) => [item, status]))
  return {
    toPlan: marked.filter(({ state }) => state === 'open').map((row) => {
      const status = statusOf.get(row.item) ?? ''
      if (!row.last_check) return { row, notice: 'not checked yet' }
      return { row, notice: ['changed', 'moved'].includes(status) ? 'file changed' : status === 'gone' ? 'file gone' : null }
    }),
    leftOut: marked.filter(({ state }) => state !== 'open').map((row) => ({ row, why: whyNotOpen(row) }))
  }
}

/** The CLI refuses all of them when one cannot be dismissed, and a planned one first has to be taken out of its feature. */
export function dismissContent(rows: readonly BacklogRow[], marks: readonly string[]): { toDismiss: BacklogRow[]; leftOut: { row: BacklogRow; why: string }[] } {
  const marked = rows.filter(({ item }) => marks.includes(item))
  return { toDismiss: marked.filter(({ state }) => state === 'open'), leftOut: marked.filter(({ state }) => state !== 'open').map((row) => ({ row, why: whyNotOpen(row) })) }
}

/** An empty value lets the planner ask. */
export function epicChoices(epics: readonly Pick<EpicSummary, 'slug' | 'name' | 'status'>[]): { value: string; label: string }[] {
  return [{ value: '', label: 'Let the planner ask' }, ...epics.filter(({ status }) => status !== 'archived').map(({ slug, name }) => ({ value: slug, label: name }))]
}

/** Null when nothing can be planned. The items become planned only when the planner has written the feature. */
export function planAction(project: string, { toPlan }: PlanContent, epic: string, as: 'one' | 'groups'): BacklogAction | null {
  if (toPlan.length === 0) return null
  return { kind: 'plan', project, items: toPlan.map(({ row }) => row.item), epic: epic || null, as }
}

export interface MarkdownContent {
  items: string[]
  text: string
  leftOut: string | null
}

/** *marks* before what the filter shows. The CLI leaves the same items out. */
export function markdownContent(rows: readonly BacklogRow[], shown: readonly BacklogRow[], marks: readonly string[], withVulnerabilities: boolean): MarkdownContent {
  const chosen = marks.length > 0 ? rows.filter(({ item }) => marks.includes(item)) : shown
  const vulnerable = chosen.filter(({ type, type_sure }) => type_sure && type === 'vulnerability').length
  const unsure = chosen.filter(({ type_sure }) => !type_sure).length
  const kept = withVulnerabilities ? 0 : vulnerable + unsure
  return {
    items: chosen.map(({ item }) => item), text: `${counted(chosen.length - kept, 'item')} will be written.`, leftOut: kept === 0 ? null : leftOutText(vulnerable, unsure)
  }
}

function leftOutText(vulnerable: number, unsure: number): string {
  const part = (count: number, one: string, many: string): string[] =>
    (count === 0 ? [] : [`${count} ${count === 1 ? 'is' : 'are'} left out because ${count === 1 ? `it is ${one}` : `they are ${many}`}`])
  return `${[
    ...part(vulnerable, 'a vulnerability', 'vulnerabilities'), ...part(unsure, 'an item of an unsure type', 'items of an unsure type')
  ].join(', and ')}.`
}

export function markdownCall(project: string, { items }: MarkdownContent, out: string, withVulnerabilities: boolean): CliMutateArgsMap['backlogMarkdown'] {
  return { project, items, out, withVulnerabilities }
}

/** What was written, and which private texts were replaced in it. */
export function writtenText({ data }: Pick<CliResult, 'data'>): string {
  const answer = (data ?? {}) as Record<string, unknown>
  const numberOf = (key: string): number => (typeof answer[key] === 'number' ? answer[key] : 0)
  const warnings = Array.isArray(answer.warnings) ? answer.warnings as { item?: string; field?: string; found?: { kind?: string; text?: string }[] }[] : []
  const replaced = warnings.map(({ item, field, found }) => `${item}, ${field}: ${(found ?? []).map(({ text, kind }) => text ?? kind).join(', ')}`)
  const [vulnerable, unsure] = [numberOf('vulnerabilities_left_out'), numberOf('unsure_type_left_out')]
  return [
    `Written to ${String(answer.path ?? 'the file')}: ${counted(numberOf('items'), 'item')}.`,
    ...(vulnerable + unsure > 0 ? [leftOutText(vulnerable, unsure)] : []),
    ...(replaced.length > 0 ? [`Private texts were replaced. ${replaced.join('; ')}.`] : [])
  ].join(' ')
}
