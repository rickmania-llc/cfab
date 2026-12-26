// The roadmap read contract the CLI answers with: `list roadmaps`, `show roadmap`, `show roadmap-log`,
// and `show feature`'s roadmap fields. Keys follow the CLI's spelling and order.

export type RoadmapItemStatus =
  | 'landed'
  | 'ready_to_run'
  | 'in_planning'
  | 'startable'
  | 'waiting'
  | 'idea'
  | 'parked'

export type RoadmapColumn = 'landed' | 'now' | 'next' | 'after' | 'later'

export type RoadmapHorizon = 'now' | 'next' | 'after' | 'later'

export interface RoadmapLane {
  id: string
  name: string
  subtitle: string | null
  index: number
}

export interface RoadmapSignOff {
  outcome: string | null
  signed_at: string | null
}

export interface RoadmapLatestRun {
  run_id: string | null
  plan_slug: string | null
  status: string | null
  qc_status: string | null
  triage_status: string | null
  test_status: string | null
  completed_at: string | null
  sign_off: RoadmapSignOff | null
}

export interface RoadmapFactoryRun {
  run_id: string | null
  status: string | null
  phase: string | null
  started_at: string | null
}

export interface RoadmapItem {
  id: string
  title: string
  lane: string
  horizon: string
  order: number
  size: string | null
  note: string | null
  brief: string | null
  depends_on: string[]
  soft_depends_on: string[]
  feature: string | null
  stub_status: string | null
  status: RoadmapItemStatus | (string & {})
  column: string
  cell_index: number
  blocked_by: string[]
  open_asks: string[]
  feature_name: string | null
  feature_status: string | null
  feature_size: string | null
  latest_run: RoadmapLatestRun | null
  factory_run: RoadmapFactoryRun | null
}

export interface RoadmapAsk {
  id: string
  title: string
  detail: string | null
  recommendation: string | null
  items: string[]
  status: string
  answer: string | null
  opened_at: string | null
  closed_at: string | null
}

export interface RoadmapCounts {
  items: number
  by_status: Record<RoadmapItemStatus, number>
  by_column: Record<RoadmapColumn, number>
  open_asks: number
  documents: number
}

export interface RoadmapLatestLog {
  seq: number | null
  at: string | null
  summary: string | null
  by: string | null
}

export interface RoadmapDocument {
  name: string
  title: string
  bytes: number
  updated_at: string | null
}

export interface RoadmapIssue {
  item: string | null
  reason: string
}

export interface RoadmapView {
  epic: string
  slug: string
  name: string
  summary: string | null
  status: string
  created_at: string | null
  updated_at: string | null
  last_activity_at: string | null
  token: string | null
  horizons: string[]
  columns: string[]
  lanes: RoadmapLane[]
  items: RoadmapItem[]
  asks: RoadmapAsk[]
  counts: RoadmapCounts
  latest_log: RoadmapLatestLog | null
  log_count: number
  documents: RoadmapDocument[]
  issues: RoadmapIssue[]
}

export interface RoadmapProblem {
  path: string
  reason: string
  message: string
  cycle?: string[]
}

export interface RoadmapSummary {
  epic: string
  slug: string
  name: string
  summary: string | null
  status: string
  created_at: string | null
  updated_at: string | null
  last_activity_at: string | null
  counts: RoadmapCounts
  latest_log: RoadmapLatestLog | null
  documents: number
  valid: true
}

export interface RoadmapInvalidEntry {
  epic: string
  slug: string
  valid: false
  problems: RoadmapProblem[]
}

export type RoadmapListEntry = RoadmapSummary | RoadmapInvalidEntry

export interface RoadmapAbsorbed {
  run_id: string | null
  signed_at: string | null
}

export interface RoadmapLogEntry {
  seq: number
  at: string | null
  by: string | null
  summary: string
  changes: string[]
  items: string[]
  docs: string[]
  absorbed: RoadmapAbsorbed[]
  status_snapshot: Record<string, unknown>
}

export interface RoadmapLog {
  total: number
  entries: RoadmapLogEntry[]
}

export interface FeatureRoadmapItem {
  roadmap: string
  roadmap_name: string
  item: string
  title: string
  lane: string
  lane_name: string | null
  horizon: string
  status: RoadmapItemStatus | (string & {})
  column: RoadmapColumn | null
}

export interface FeatureRoadmapIssue {
  roadmap: string
  reason: string
}

export interface FeatureRoadmapItems {
  items: FeatureRoadmapItem[]
  issues: FeatureRoadmapIssue[]
}

export type RoadmapDetailTab = 'graph' | 'items' | 'documents' | 'log'

export interface RoadmapItemsSort {
  column: string
  direction: 'asc' | 'desc'
}

export interface RoadmapItemsFilter {
  text: string
  statuses: string[]
  lanes: string[]
  openAsksOnly: boolean
}

export type RoadmapAvailableKind = 'roadmaps' | 'epics' | 'features'

/** Every roadmap read resolves to one of these states, never a throw. */
export type RoadmapRead<T> =
  | { state: 'ok'; data: T }
  | { state: 'unavailable' }
  | { state: 'not_found'; available: string[]; availableKind: RoadmapAvailableKind | null }
  | { state: 'invalid'; problems: RoadmapProblem[] }
  | { state: 'error'; message: string }
