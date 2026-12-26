// The roadmap item status vocabulary: labels and theme token pairs, apart from StatusBadge's shared table so
// item statuses never collide with another entity's.

import type { FeatureRoadmapItem, RoadmapColumn, RoadmapItemStatus } from '../types/roadmap'

/** The seven statuses in the order the status bar and the legend draw them. */
export const ROADMAP_STATUSES: readonly RoadmapItemStatus[] = [
  'landed', 'ready_to_run', 'in_planning', 'startable', 'waiting', 'idea', 'parked'
]

export interface RoadmapStatusStyle {
  label: string
  /** The `--cfab-<token>` pair: `<token>` for the stroke and word, `<token>-bg` for the fill. */
  token: string
  dimmed: boolean
}

const STYLES: Record<RoadmapItemStatus, RoadmapStatusStyle> = {
  landed: { label: 'Landed', token: 'status-executed', dimmed: false },
  ready_to_run: { label: 'Ready to run', token: 'status-active', dimmed: false },
  in_planning: { label: 'In planning', token: 'status-milestone', dimmed: false },
  startable: { label: 'Startable', token: 'status-dev-frd', dimmed: false },
  waiting: { label: 'Waiting', token: 'status-waiting', dimmed: false },
  idea: { label: 'Idea', token: 'status-neutral', dimmed: false },
  parked: { label: 'Parked', token: 'status-neutral', dimmed: true }
}

/** An unknown status keeps its raw text and draws neutral. */
export function roadmapStatusStyle(status: string): RoadmapStatusStyle {
  return Object.hasOwn(STYLES, status) ? STYLES[status as RoadmapItemStatus] : { label: status, token: 'status-neutral', dimmed: false }
}

const COLUMN_LABELS: Record<RoadmapColumn, string> = {
  landed: 'Landed',
  now: 'Now',
  next: 'Next',
  after: 'After',
  later: 'Later'
}

/** Columns and horizons share these labels; an unknown name reads as itself. */
export function columnLabel(column: string): string {
  return Object.hasOwn(COLUMN_LABELS, column) ? COLUMN_LABELS[column as RoadmapColumn] : column
}

/** "On roadmap: <item> · <column label> · <roadmap name>"; the horizon stands in only when there is no column. */
export function chipLabel(entry: FeatureRoadmapItem): string {
  return `On roadmap: ${entry.item} · ${columnLabel(entry.column ?? entry.horizon)} · ${entry.roadmap_name}`
}
