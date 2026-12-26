// Narrowing for the roadmap wire shapes, shared by the roadmap reader and the contract harness.

import type {
  FeatureRoadmapIssue,
  FeatureRoadmapItem,
  FeatureRoadmapItems,
  RoadmapAbsorbed,
  RoadmapAsk,
  RoadmapColumn,
  RoadmapCounts,
  RoadmapDocument,
  RoadmapFactoryRun,
  RoadmapInvalidEntry,
  RoadmapIssue,
  RoadmapItem,
  RoadmapItemStatus,
  RoadmapLane,
  RoadmapLatestLog,
  RoadmapLatestRun,
  RoadmapListEntry,
  RoadmapLog,
  RoadmapLogEntry,
  RoadmapProblem,
  RoadmapSummary,
  RoadmapView
} from './types/roadmap'

export const ROADMAP_ITEM_STATUSES: readonly RoadmapItemStatus[] = [
  'landed', 'ready_to_run', 'in_planning', 'startable', 'waiting', 'idea', 'parked'
]

export const ROADMAP_COLUMNS: readonly RoadmapColumn[] = ['landed', 'now', 'next', 'after', 'later']

type Rec = Record<string, unknown>

function isRecord(value: unknown): value is Rec {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function text(value: unknown): string | null {
  return typeof value === 'string' ? value : null
}

function count(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

function int(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((entry): entry is string => typeof entry === 'string') : []
}

function records(value: unknown): Rec[] {
  return Array.isArray(value) ? value.filter(isRecord) : []
}

function isColumn(value: unknown): value is RoadmapColumn {
  return typeof value === 'string' && (ROADMAP_COLUMNS as readonly string[]).includes(value)
}

function signOff(value: unknown): RoadmapLatestRun['sign_off'] {
  if (!isRecord(value)) return null
  return { outcome: text(value.outcome), signed_at: text(value.signed_at) }
}

function latestRun(value: unknown): RoadmapLatestRun | null {
  if (!isRecord(value)) return null
  return {
    run_id: text(value.run_id),
    plan_slug: text(value.plan_slug),
    status: text(value.status),
    qc_status: text(value.qc_status),
    triage_status: text(value.triage_status),
    test_status: text(value.test_status),
    completed_at: text(value.completed_at),
    sign_off: signOff(value.sign_off)
  }
}

function factoryRun(value: unknown): RoadmapFactoryRun | null {
  if (!isRecord(value)) return null
  return { run_id: text(value.run_id), status: text(value.status), phase: text(value.phase), started_at: text(value.started_at) }
}

function counts(value: unknown): RoadmapCounts {
  const source = isRecord(value) ? value : {}
  const byStatus = isRecord(source.by_status) ? source.by_status : {}
  const byColumn = isRecord(source.by_column) ? source.by_column : {}
  return {
    items: count(source.items),
    by_status: Object.fromEntries(ROADMAP_ITEM_STATUSES.map((key) => [key, count(byStatus[key])])) as RoadmapCounts['by_status'],
    by_column: Object.fromEntries(ROADMAP_COLUMNS.map((key) => [key, count(byColumn[key])])) as RoadmapCounts['by_column'],
    open_asks: count(source.open_asks),
    documents: count(source.documents)
  }
}

function latestLog(value: unknown): RoadmapLatestLog | null {
  if (!isRecord(value)) return null
  return { seq: int(value.seq), at: text(value.at), summary: text(value.summary), by: text(value.by) }
}

function lane(value: Rec, index: number): RoadmapLane | null {
  if (typeof value.id !== 'string') return null
  return { id: value.id, name: text(value.name) ?? value.id, subtitle: text(value.subtitle), index: int(value.index) ?? index }
}

function item(value: Rec): RoadmapItem | null {
  if (typeof value.id !== 'string') return null
  return {
    id: value.id,
    title: text(value.title) ?? '',
    lane: text(value.lane) ?? '',
    horizon: text(value.horizon) ?? '',
    order: count(value.order),
    size: text(value.size),
    note: text(value.note),
    brief: text(value.brief),
    depends_on: strings(value.depends_on),
    soft_depends_on: strings(value.soft_depends_on),
    feature: text(value.feature),
    stub_status: text(value.stub_status),
    status: text(value.status) ?? '',
    column: text(value.column) ?? '',
    cell_index: count(value.cell_index),
    blocked_by: strings(value.blocked_by),
    open_asks: strings(value.open_asks),
    feature_name: text(value.feature_name),
    feature_status: text(value.feature_status),
    feature_size: text(value.feature_size),
    latest_run: latestRun(value.latest_run),
    factory_run: factoryRun(value.factory_run)
  }
}

function ask(value: Rec): RoadmapAsk | null {
  if (typeof value.id !== 'string') return null
  return {
    id: value.id,
    title: text(value.title) ?? '',
    detail: text(value.detail),
    recommendation: text(value.recommendation),
    items: strings(value.items),
    status: text(value.status) ?? '',
    answer: text(value.answer),
    opened_at: text(value.opened_at),
    closed_at: text(value.closed_at)
  }
}

function documentEntry(value: Rec): RoadmapDocument | null {
  if (typeof value.name !== 'string') return null
  return { name: value.name, title: text(value.title) ?? value.name, bytes: count(value.bytes), updated_at: text(value.updated_at) }
}

function issue(value: Rec): RoadmapIssue | null {
  if (typeof value.reason !== 'string') return null
  return { item: text(value.item), reason: value.reason }
}

function problem(value: Rec): RoadmapProblem {
  const out: RoadmapProblem = { path: text(value.path) ?? '', reason: text(value.reason) ?? 'invalid', message: text(value.message) ?? '' }
  if (Array.isArray(value.cycle)) out.cycle = strings(value.cycle)
  return out
}

function present<T>(values: (T | null)[]): T[] {
  return values.filter((value): value is T => value !== null)
}

export function asRoadmapProblems(value: unknown): RoadmapProblem[] {
  return records(value).map(problem)
}

export function asRoadmapView(data: unknown): RoadmapView | null {
  if (!isRecord(data)) return null
  if (!Array.isArray(data.lanes) || !Array.isArray(data.items) || !Array.isArray(data.columns)) return null
  return {
    epic: text(data.epic) ?? '',
    slug: text(data.slug) ?? '',
    name: text(data.name) ?? text(data.slug) ?? '',
    summary: text(data.summary),
    status: text(data.status) ?? '',
    created_at: text(data.created_at),
    updated_at: text(data.updated_at),
    last_activity_at: text(data.last_activity_at),
    token: text(data.token),
    horizons: strings(data.horizons),
    columns: strings(data.columns),
    lanes: present(records(data.lanes).map(lane)),
    items: present(records(data.items).map(item)),
    asks: present(records(data.asks).map(ask)),
    counts: counts(data.counts),
    latest_log: latestLog(data.latest_log),
    log_count: count(data.log_count),
    documents: present(records(data.documents).map(documentEntry)),
    issues: present(records(data.issues).map(issue))
  }
}

function listEntry(value: Rec): RoadmapListEntry | null {
  if (typeof value.epic !== 'string' || typeof value.slug !== 'string') return null
  if (value.valid === false) {
    const invalid: RoadmapInvalidEntry = { epic: value.epic, slug: value.slug, valid: false, problems: asRoadmapProblems(value.problems) }
    return invalid
  }
  const summary: RoadmapSummary = {
    epic: value.epic,
    slug: value.slug,
    name: text(value.name) ?? value.slug,
    summary: text(value.summary),
    status: text(value.status) ?? '',
    created_at: text(value.created_at),
    updated_at: text(value.updated_at),
    last_activity_at: text(value.last_activity_at),
    counts: counts(value.counts),
    latest_log: latestLog(value.latest_log),
    documents: count(value.documents),
    valid: true
  }
  return summary
}

export function asRoadmapList(data: unknown): RoadmapListEntry[] | null {
  if (!Array.isArray(data)) return null
  return present(data.filter(isRecord).map(listEntry))
}

function absorbed(value: Rec): RoadmapAbsorbed {
  return { run_id: text(value.run_id), signed_at: text(value.signed_at) }
}

function logEntry(value: Rec): RoadmapLogEntry {
  return {
    seq: count(value.seq),
    at: text(value.at),
    by: text(value.by),
    summary: text(value.summary) ?? '',
    changes: strings(value.changes),
    items: strings(value.items),
    docs: strings(value.docs),
    absorbed: records(value.absorbed).map(absorbed),
    status_snapshot: isRecord(value.status_snapshot) ? value.status_snapshot : {}
  }
}

export function asRoadmapLog(data: unknown): RoadmapLog | null {
  if (!isRecord(data) || !Array.isArray(data.entries)) return null
  const entries = records(data.entries).map(logEntry)
  return { total: int(data.total) ?? entries.length, entries }
}

function featureItem(value: Rec): FeatureRoadmapItem | null {
  if (typeof value.roadmap !== 'string' || typeof value.item !== 'string') return null
  return {
    roadmap: value.roadmap,
    roadmap_name: text(value.roadmap_name) ?? value.roadmap,
    item: value.item,
    title: text(value.title) ?? '',
    lane: text(value.lane) ?? '',
    lane_name: text(value.lane_name),
    horizon: text(value.horizon) ?? '',
    status: text(value.status) ?? '',
    column: isColumn(value.column) ? value.column : null
  }
}

function featureIssue(value: Rec): FeatureRoadmapIssue | null {
  if (typeof value.roadmap !== 'string') return null
  return { roadmap: value.roadmap, reason: text(value.reason) ?? 'unreadable' }
}

export function asRoadmapItems(data: unknown): FeatureRoadmapItems | null {
  if (!isRecord(data) || !Array.isArray(data.roadmap_items)) return null
  return {
    items: present(records(data.roadmap_items).map(featureItem)),
    issues: present(records(data.roadmap_issues).map(featureIssue))
  }
}
