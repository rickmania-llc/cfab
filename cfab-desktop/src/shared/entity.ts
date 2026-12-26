// The `EntityRef` union: the typed result of `resolveEntityRef`, behind EntityChip icons and MarkdownViewer
// store links. Type-only, safe in every process. Not the watcher's unrelated `EntityRef` in types/topics.
import type { ReportType } from './types/planning'

export interface EpicRef {
  epic: string
}

export interface QuestRef {
  epic: string
  quest: string
}

export interface ShardRef {
  epic: string
  quest: string
  shard: string
}

export interface FeatureRef {
  epic: string
  feature: string
}

export interface RdRef {
  epic: string
  feature: string
  rd: string
}

export interface PlanRef {
  epic: string
  feature: string
  plan: string
}

export interface ReportRef {
  epic: string
  feature: string
  run: string
  reportType: ReportType
}

export interface ProjectRef {
  project: string
}

export interface SystemRef {
  project: string
  slug: string
}

export interface IntegrationRef {
  slug: string
}

export interface CodeMapNodeRef {
  project: string
  path: string
}

/** A factory run by `run_id`; opens the run monitor. */
export interface RunRef {
  run: string
}

/** A run's own report, from layouts saved before run artifacts; opened as the matching `run-artifact`. */
export interface FactoryReportRef {
  run: string
  reportType: 'qc-report' | 'triage-report' | 'e2e'
}

/** A diff to open in the diff review; `runRef` is the fallback run id when the artifact names none. */
export interface DiffRef {
  diffArtifactPath: string
  runRef?: string
}

/** One file of a factory run, in its run dir or, with `mirror`, in the feature's planning-store mirror. */
export interface RunArtifactRef {
  run: string
  /** The file's path relative to the run folder, e.g. `findings.json` or `evidence/M-1/p1-01-total.png`. */
  name: string
  mirror?: { epic: string; feature: string }
  /** The kind the run's artifacts map gives the file; without it the file-name table decides. */
  kind?: string
  /** A legacy run with no artifacts map: its panel keeps the id and report-type label it had before run artifacts existed. */
  legacy?: boolean
}

/** A roadmap of an epic; `doc` opens its Documents tab on that document, `item` its graph with that item's drawer. */
export interface RoadmapRef {
  epic: string
  roadmap: string
  doc?: string
  item?: string
}

export type EntityRef =
  | { entityType: 'epic'; ref: EpicRef }
  | { entityType: 'quest'; ref: QuestRef }
  | { entityType: 'grail'; ref: QuestRef }
  | { entityType: 'shard'; ref: ShardRef }
  | { entityType: 'feature'; ref: FeatureRef }
  | { entityType: 'rd'; ref: RdRef }
  | { entityType: 'plan'; ref: PlanRef }
  | { entityType: 'report'; ref: ReportRef }
  | { entityType: 'project'; ref: ProjectRef }
  | { entityType: 'system'; ref: SystemRef }
  | { entityType: 'integration'; ref: IntegrationRef }
  | { entityType: 'code-map-node'; ref: CodeMapNodeRef }
  | { entityType: 'run'; ref: RunRef }
  | { entityType: 'factory-report'; ref: FactoryReportRef }
  | { entityType: 'diff'; ref: DiffRef }
  | { entityType: 'run-artifact'; ref: RunArtifactRef }
  | { entityType: 'roadmap'; ref: RoadmapRef }

export type EntityType = EntityRef['entityType']
