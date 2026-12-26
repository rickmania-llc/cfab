// Planning-domain types (RD R1 -- d3-store-read-layer). Adopted verbatim
// from the ui-port-inventory grail's Type Contract (cross-checked against
// `cfab-ui/frontend/src/types/planning.ts`) -- no additive fields land
// here (the two Wave-3 additions target knowledge.ts and factory.ts). Lives
// in `src/shared/` so both the main-process loaders and the renderer's
// future read hooks type-check against one source.

export interface EpicSummary {
  slug: string
  name: string
  status: 'active' | 'complete' | 'archived'
  quest_count: number
  quest_complete: number
  feature_count: number
  feature_complete: number
  feature_executed: number
  feature_dev_frd: number
  feature_dev_frd_executed: number
  related_projects: string[]
  created_at?: string
  updated_at?: string
}

export interface EpicListResponse {
  epics: EpicSummary[]
}

/** Optional filter for `store.getEpics` (RD API Surface table). */
export interface EpicsFilter {
  status?: EpicSummary['status']
}

export interface QuestSummary {
  slug: string
  name: string
  status: 'pending' | 'researching' | 'complete'
  created_by_feature?: string
}

export interface FeatureSummary {
  slug: string
  name: string
  status:
    | 'created'
    | 'defined'
    | 'ready'
    | 'rds_complete'
    | 'planning'
    | 'complete'
    | 'executed'
    | 'dev_frd'
  type?: 'standard' | 'dev_frd'
  quest_progress?: string
  rd_progress?: string
  plan_progress?: string
}

/** One epic's features and quests as the epic Export dialog selects them. */
export interface EpicSelectionData {
  slug: string
  name: string
  status: string
  features: {
    slug: string
    name: string
    status: string
    type: string
    quest_refs: string[]
    depends_on: string[]
  }[]
  quests: { slug: string; name: string; status: string }[]
}

export interface Epic {
  slug: string
  name: string
  status: string
  description: string
  related_projects: string[]
  quests: QuestSummary[]
  features: FeatureSummary[]
  created_at?: string
  updated_at?: string
}

export interface ShardSummary {
  slug: string
  question: string
  status: 'pending' | 'in_progress' | 'complete'
  priority: number
  depends_on: string[]
  completed_at?: string
}

export interface Quest {
  slug: string
  name: string
  status: string
  goal_summary: string
  goal_content: string
  shard_map: ShardSummary[]
  referenced_by_features: string[]
  related_projects: string[]
  related_systems: string[]
  created_at?: string
  updated_at?: string
}

export interface GrailDocument {
  quest_slug: string
  content: string
  exists: boolean
}

export interface ShardDocument {
  slug: string
  question: string
  status: string
  content: string
  exists: boolean
}

export interface QuestRef {
  slug: string
  status: string
  provides: string
  grail_path: string
}

export interface RDSummary {
  slug: string
  name: string
  scope: string
  layer: string
  status: string
  path: string
}

export interface PlanSummary {
  slug: string
  name: string
  rd_slug: string
  status: string
  path: string
  stories: number
  executed?: boolean
}

export interface SignOffWaiver {
  case: string
  note: string
}

/** A reviewer's sign-off on a recorded run; `outcome` stays the raw string so an unknown value is shown, not guessed. */
export interface SignOff {
  outcome: string
  signed_at: string | null
  waivers: SignOffWaiver[]
  run_waiver: string | null
  note: string | null
  by: string | null
}

/**
 * One `feature.json` `factory_runs[]` entry, mapped field by field. The fields after `diff_path`
 * appear only when the entry carries them, so an older entry maps exactly as it always did.
 */
export interface FactoryRunRef {
  run_id: string
  plan_slug: string
  started_at?: string
  completed_at?: string
  status: string
  qc_status?: string
  triage_status?: string
  qc_report_path: string
  triage_report_path: string
  manual_test_suite_path: string
  manual_test_count: number
  diff_path?: string
  source?: string
  pipeline_version?: string
  deploy_commit?: string
  test_status?: string
  test_status_reason?: string | null
  test_track?: { id: string; label: string }
  findings_path?: string
  e2e_results_path?: string
  test_report_path?: string
  evidence_index_path?: string
  sign_off?: SignOff | null
  /** A malformed element reads as null, so it still counts as the latest. */
  sign_off_history?: Array<SignOff | null>
}

/** A run's `factory_runs[]` entry and the feature that recorded it. */
export interface RunRecord {
  epic: string
  feature: string
  entry: FactoryRunRef
}

/** One top-level file (or the `evidence/` folder) of a run's planning-store mirror; names only, never contents. */
export interface RunMirrorEntry {
  name: string
  kind: string
}

/** The scope behind a feature's size, as written by hand or by an agent, so any field may hold another type. */
export interface SizeDetails {
  requirements?: number | string
  codebases?: string[] | string
  test_surface?: string
  risk?: string[] | string
  compared_with?: string[] | string
  note?: string
  /** Legacy time estimates that older features still carry; nothing writes them now. */
  sprint_estimate?: string
  duration?: string
}

export interface Feature {
  slug: string
  name: string
  status: string
  type?: 'standard' | 'dev_frd'
  size?: string
  size_details?: SizeDetails
  frd_content: string
  quest_refs: QuestRef[]
  related_projects: string[]
  related_systems: string[]
  related_integrations: string[]
  rds: RDSummary[]
  plans: PlanSummary[]
  factory_runs: FactoryRunRef[]
  created_at?: string
  updated_at?: string
}

export interface DocumentContent {
  path: string
  content: string
  exists: boolean
}

/**
 * `store.getReport`'s report-kind facet (RD "Ref shapes" note):
 * `reportType ∈ {qc-report, triage-report, e2e}` (+ `diff`, returned as
 * uninterpreted text for D:13's diff-viewer).
 */
export type ReportType = 'qc-report' | 'triage-report' | 'e2e' | 'diff'
