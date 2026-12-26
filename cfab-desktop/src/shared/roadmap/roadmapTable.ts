// Orderings and filters for the roadmap panel's lists: the asks under the graph and the Items tab.

import type { RoadmapAsk, RoadmapItem, RoadmapItemsFilter, RoadmapItemsSort, RoadmapLane } from '../types/roadmap'
import { ROADMAP_STATUSES } from './roadmapStatus'

function openedAt(ask: RoadmapAsk): number {
  const ms = ask.opened_at ? Date.parse(ask.opened_at) : Number.NaN
  return Number.isNaN(ms) ? Number.POSITIVE_INFINITY : ms
}

function oldestFirst(asks: RoadmapAsk[]): RoadmapAsk[] {
  return asks
    .map((ask, index) => ({ ask, index, at: openedAt(ask) }))
    .sort((a, b) => (a.at === b.at ? a.index - b.index : a.at < b.at ? -1 : 1))
    .map(({ ask }) => ask)
}

/** Open asks, then answered and withdrawn ones, each oldest first by parsed `opened_at`, ties in stored order. */
export function sortAsks(asks: readonly RoadmapAsk[]): { open: RoadmapAsk[]; closed: RoadmapAsk[] } {
  return {
    open: oldestFirst(asks.filter((ask) => ask.status === 'open')),
    closed: oldestFirst(asks.filter((ask) => ask.status !== 'open'))
  }
}

const SIZES = ['S', 'M', 'L', 'XL']
const HORIZONS = ['now', 'next', 'after', 'later']

/** Unknown values sort last, so a value from a newer cfab still lists instead of breaking the order. */
function rank(order: readonly string[], value: string | null): number {
  const index = value === null ? -1 : order.indexOf(value)
  return index === -1 ? order.length : index
}

function compareText(a: string | null, b: string | null): number {
  return (a ?? '').localeCompare(b ?? '')
}

function dependencyCount(item: RoadmapItem): number {
  return item.depends_on.length + item.soft_depends_on.length
}

function dependencyText(item: RoadmapItem): string {
  return [...item.depends_on, ...item.soft_depends_on].join(' ')
}

/** Items in the table's order: the graph's reading order by default, else by one column, ties in reading order. */
export function sortItems(
  items: readonly RoadmapItem[],
  lanes: readonly RoadmapLane[],
  columns: readonly string[],
  sort?: RoadmapItemsSort
): RoadmapItem[] {
  const laneOrder = [...lanes].sort((a, b) => a.index - b.index).map((lane) => lane.id)
  const reading = (a: RoadmapItem, b: RoadmapItem): number =>
    rank(laneOrder, a.lane) - rank(laneOrder, b.lane) || rank(columns, a.column) - rank(columns, b.column) || a.cell_index - b.cell_index
  const keys: Record<string, (a: RoadmapItem, b: RoadmapItem) => number> = {
    id: (a, b) => a.id.localeCompare(b.id),
    title: (a, b) => a.title.localeCompare(b.title),
    lane: (a, b) => rank(laneOrder, a.lane) - rank(laneOrder, b.lane),
    horizon: (a, b) => rank(HORIZONS, a.horizon) - rank(HORIZONS, b.horizon),
    column: (a, b) => rank(columns, a.column) - rank(columns, b.column),
    status: (a, b) => rank(ROADMAP_STATUSES, a.status) - rank(ROADMAP_STATUSES, b.status),
    size: (a, b) => rank(SIZES, a.feature_size ?? a.size) - rank(SIZES, b.feature_size ?? b.size),
    feature: (a, b) => compareText(a.feature, b.feature),
    depends_on: (a, b) => dependencyCount(a) - dependencyCount(b) || compareText(dependencyText(a), dependencyText(b)),
    markers: (a, b) => Number(Boolean(a.factory_run)) - Number(Boolean(b.factory_run)) || a.open_asks.length - b.open_asks.length
  }
  const key = sort ? keys[sort.column] : undefined
  const sign = sort?.direction === 'desc' ? -1 : 1
  return [...items].sort((a, b) => (key ? sign * key(a, b) : 0) || reading(a, b))
}

/** Every condition must hold: text over id and title ignoring case, any chosen status, any chosen lane, open asks only. */
export function filterItems(items: readonly RoadmapItem[], filter: RoadmapItemsFilter): RoadmapItem[] {
  const text = filter.text.trim().toLowerCase()
  return items.filter((item) =>
    (!text || item.id.toLowerCase().includes(text) || item.title.toLowerCase().includes(text)) &&
    (filter.statuses.length === 0 || filter.statuses.includes(item.status)) &&
    (filter.lanes.length === 0 || filter.lanes.includes(item.lane)) &&
    (!filter.openAsksOnly || item.open_asks.length > 0)
  )
}
