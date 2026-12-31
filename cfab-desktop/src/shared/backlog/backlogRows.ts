// What the table of a backlog shows, and what may be done with an item. The CLI is asked once; the rest is worked out here.

import type { BacklogRow } from '../backlogShapes'
import { FIRST_VIEW, IMPACTS, STATES, TYPES, type BacklogColumn, type BacklogFilter, type BacklogSort, type BacklogView, type StateFilter } from './backlogView'

export type ItemState = (typeof STATES)[number]

const timeOf = (at: string | null | undefined): number => {
  const time = at ? Date.parse(at) : Number.NaN
  return Number.isNaN(time) ? Number.NEGATIVE_INFINITY : time
}
// A word that only a newer CLI knows comes last.
const rank = (order: readonly string[], word: string): number => {
  const place = order.indexOf(word)
  return place < 0 ? order.length : place
}
const between = (one: number, other: number): number => (one === other ? 0 : one < other ? -1 : 1)

const ORDERS: Record<BacklogColumn, (one: BacklogRow, other: BacklogRow) => number> = {
  number: (one, other) => one.number - other.number,
  title: (one, other) => one.title.localeCompare(other.title),
  type: (one, other) => rank(TYPES, one.type) - rank(TYPES, other.type),
  impact: (one, other) => rank(IMPACTS, one.impact) - rank(IMPACTS, other.impact),
  state: (one, other) => rank(STATES, one.state) - rank(STATES, other.state),
  seen: (one, other) => one.sighting_count - other.sighting_count,
  // By age and not by date: the youngest comes first.
  age: (one, other) => between(timeOf(other.created_at), timeOf(one.created_at)),
  checked: (one, other) => between(timeOf(other.last_check?.at), timeOf(one.last_check?.at))
}

function sorted(rows: BacklogRow[], sort: BacklogSort | null): BacklogRow[] {
  const byNumber = ORDERS.number
  if (!sort) return rows.sort((one, other) => ORDERS.impact(one, other) || ORDERS.age(other, one) || byNumber(one, other))
  const turn = sort.isDown ? -1 : 1
  return rows.sort((one, other) => turn * ORDERS[sort.column](one, other) || byNumber(one, other))
}

/** Joined items are part of another one and no rows of their own. */
export function standing(rows: readonly BacklogRow[]): BacklogRow[] {
  return rows.filter((row) => row.merged_into === null)
}

export function placeText(place: { path: string | null; line: number | null } | null): string | null {
  if (!place?.path) return null
  return place.line === null ? place.path : `${place.path}:${place.line}`
}

function holds(row: BacklogRow, words: string): boolean {
  const wanted = words.trim().toLowerCase()
  return wanted === '' || [String(row.number), row.item, row.title, row.description, placeText(row.place) ?? ''].some((text) => text.toLowerCase().includes(wanted))
}

function fits(row: BacklogRow, { state, type, impact }: BacklogFilter, words: string): boolean {
  return (state === 'all' || row.state === state) && (type === null || row.type === type) && (impact === null || row.impact === impact) && holds(row, words)
}

export function shownRows(rows: readonly BacklogRow[], { filter, sort }: Pick<BacklogView, 'filter' | 'sort'>, words = ''): BacklogRow[] {
  return sorted(standing(rows).filter((row) => fits(row, filter, words)), sort)
}

export function sortAfter(sort: BacklogSort | null, column: BacklogColumn): BacklogSort | null {
  if (sort?.column !== column) return { column, isDown: false }
  return sort.isDown ? null : { column, isDown: true }
}

export function stateChoices(rows: readonly BacklogRow[]): { state: StateFilter; label: string; count: number }[] {
  const all = standing(rows)
  return [
    ...STATES.map((state) => ({ state, label: capital(state), count: all.filter((row) => row.state === state).length })),
    { state: 'all' as const, label: 'All', count: all.length }
  ]
}

export function capital(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1)
}

export type FilterPart = 'words' | 'impact' | 'type' | 'state'

export interface EmptyResult {
  text: string
  takeOff: FilterPart[]
}

/** Names the one filter that hides everything, or all of them when it takes several. */
export function emptyResult(rows: readonly BacklogRow[], filter: BacklogFilter, words: string): EmptyResult {
  const free = FIRST_VIEW.filter
  const parts: [FilterPart, string, boolean, BacklogFilter, string][] = [
    ['words', `the search for “${words.trim()}”`, words.trim() !== '', filter, ''],
    ['impact', `the impact “${capital(filter.impact ?? '')}”`, filter.impact !== null, { ...filter, impact: free.impact }, words],
    ['type', `the type “${capital(filter.type ?? '')}”`, filter.type !== null, { ...filter, type: free.type }, words],
    ['state', `the state “${capital(filter.state)}”`, filter.state !== 'all', { ...filter, state: 'all' }, words]
  ]
  const active = parts.filter(([, , isActive]) => isActive)
  const alone = active.find(([, , , without, left]) => shownRows(rows, { filter: without, sort: null }, left).length > 0)
  const named = alone ? [alone] : active
  return { text: `No item fits. Take off ${named.map(([, name]) => name).join(' and ')}.`, takeOff: named.map(([part]) => part) }
}

export function without(filter: BacklogFilter, parts: readonly FilterPart[]): BacklogFilter {
  return {
    state: parts.includes('state') ? 'all' : filter.state, type: parts.includes('type') ? null : filter.type, impact: parts.includes('impact') ? null : filter.impact
  }
}

/** The rows that are drawn: those in the window and a few around it. *last* is not one of them. */
export function drawnRows(count: number, rowHeight: number, top: number, height: number, around = 8): { first: number; last: number } {
  const seen = Math.ceil(Math.max(height, 0) / rowHeight) + 1
  const start = Math.min(Math.max(0, Math.floor(top / rowHeight)), Math.max(0, count - seen))
  return { first: Math.max(0, start - around), last: Math.min(count, start + seen + around) }
}

/** The row that a key goes to, counted from 0, or null for another key. */
export function rowAfter(key: string, at: number, count: number): number | null {
  const last = count - 1
  if (last < 0) return null
  switch (key) {
    case 'ArrowDown': return Math.min(at + 1, last)
    case 'ArrowUp': return Math.max(at - 1, 0)
    case 'Home': return 0
    case 'End': return last
    default: return null
  }
}

export function neighbours(shown: readonly string[], item: string): { previous: string | null; next: string | null } {
  const at = shown.indexOf(item)
  return at < 0 ? { previous: null, next: null } : { previous: shown[at - 1] ?? null, next: shown[at + 1] ?? null }
}

const NEXT_STATES: Record<ItemState, readonly ItemState[]> = {
  open: ['planned', 'fixed', 'dismissed'], planned: ['open', 'fixed', 'dismissed'], fixed: ['open'], dismissed: ['open']
}

/** The states that the CLI allows from here. */
export function statesAfter(state: string): readonly ItemState[] {
  return NEXT_STATES[state as ItemState] ?? []
}

export type ItemAct = 'plan' | 'check' | 'dismiss' | 'takeOut' | 'reopen'

export function actsOf(state: string): readonly ItemAct[] {
  if (state === 'open') return ['plan', 'check', 'dismiss']
  return state === 'planned' ? ['takeOut', 'check'] : ['reopen']
}

export type RowChange = Partial<Pick<BacklogRow, 'type' | 'impact' | 'state'>>

/** What the user has just changed, by item, and when the store had last touched the item before that. */
export type OnTheWay = Readonly<Record<string, { change: RowChange; before: string | null }>>

const changed = <Row extends RowChange & { type_sure: boolean }>(row: Row, { change }: OnTheWay[string]): Row =>
  ({ ...row, ...change, ...(change.type ? { type_sure: true } : {}) })

export function withOnTheWay<Row extends RowChange & { item: string; type_sure: boolean }>(rows: readonly Row[], changes: OnTheWay): Row[] {
  return rows.map((row) => (changes[row.item] ? changed(row, changes[row.item]) : row))
}

/** The changes that the list from the store does not have yet. */
export function stillOnTheWay(rows: readonly BacklogRow[], changes: OnTheWay): OnTheWay {
  const stored = new Map(rows.map((row) => [row.item, row]))
  const left = Object.entries(changes).filter(([item, { change, before }]) => {
    const row = stored.get(item)
    return row?.updated_at === before && Object.entries(change).some(([key, value]) => row[key as keyof RowChange] !== value)
  })
  return left.length === Object.keys(changes).length ? changes : Object.fromEntries(left)
}

/** Shows a change at once and takes it back when the CLI refuses it. Null when it was taken, else the CLI's words. */
export async function changeAtOnce(
  show: (change: RowChange | null) => void, change: RowChange, send: () => Promise<{ ok: boolean; message?: string }>
): Promise<string | null> {
  show(change)
  const { ok, message } = await send().catch((error: unknown) => ({ ok: false, message: error instanceof Error ? error.message : String(error) }))
  if (ok) return null
  show(null)
  return message ?? 'The change was refused.'
}
