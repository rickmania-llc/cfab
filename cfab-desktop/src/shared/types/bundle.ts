// Argument and wire types for the `cfab export` / `cfab import` bundle verbs.
// Wire field names are the CLI's own (snake_case), so the renderer reads them as sent.

export type BundleAction = 'replace' | 'skip'

export type BundleClass = 'new' | 'newer' | 'older' | 'identical' | 'diverged'

export interface KnowledgeExportArgs {
  kind?: 'knowledge'
  projects: string[]
  allProjects?: boolean
  includePlanning?: boolean
  out: string
  allowResidue?: boolean
  encrypt?: boolean
}

export interface EpicExportArgs {
  kind: 'epic'
  epic: string
  features: string[]
  quests: string[]
  out: string
  encrypt?: boolean
}

export type ExportArgs = KnowledgeExportArgs | EpicExportArgs

export interface ImportPreviewArgs {
  file: string
  password?: string
}

export interface ImportDecisions {
  projects: Record<string, BundleAction>
  integrations: Record<string, BundleAction>
  planning: BundleAction
}

export type ImportApplyMode = 'decisions' | 'replace-newer' | 'replace-all'

export interface ImportApplyArgs {
  file: string
  mode: ImportApplyMode
  decisions?: ImportDecisions
  password?: string
}

export interface ExportProjectSummary {
  id: string
  files: number
  content_hash: string
  rewrites: number
}

export interface ResidueItem {
  file: string
  line: number
  path: string
}

export interface ExportData {
  out: string
  content: string[]
  projects: ExportProjectSummary[]
  integrations_included: string[]
  integrations_excluded: { id: string; missing_projects: string[] }[]
  planning: { epic_count: number; file_count: number; bytes: number } | null
  skipped_files: { path: string; reason: string }[]
  rewrites_total: number
  residue: ResidueItem[]
  residue_count: number
  residue_truncated: boolean
  bytes_uncompressed: number
  warnings: string[]
  encrypted: boolean
  password: string | null
}

export interface ImportProjectSide {
  indexed_at: string | null
  git_commit: string | null
  branch: string | null
  git_remote: string | null
  content_hash: string
}

export interface ImportProjectRow {
  id: string
  name: string
  class: BundleClass
  incoming: ImportProjectSide
  local: ImportProjectSide | null
  warnings: string[]
  default_action: BundleAction
  local_resolution: { exists: boolean; path: string | null } | null
}

export interface ImportIntegrationRow {
  id: string
  class: BundleClass
  projects: string[]
  incoming: { updated_at: string | null; documented_at: string | null }
  local: { updated_at: string | null; documented_at: string | null; content_hash: string } | null
  default_action: BundleAction
  blocked_by: string[]
}

export interface ImportPlanningSummary {
  incoming_epics: number
  local_epics: number
  local_only_epics: { slug: string; name: string | null; status: string | null }[]
  incoming_latest_updated_at: string | null
  local_latest_updated_at: string | null
  default_action: 'skip'
  blocked_by_runs: string[]
}

export interface KnowledgeImportPreviewData {
  mode: 'preview'
  encrypted: boolean
  /** Absent from a CLI that predates epic bundles. */
  content?: string[]
  projects: ImportProjectRow[]
  integrations: ImportIntegrationRow[]
  planning: ImportPlanningSummary | null
}

export type EpicItemAction = 'new' | 'replace'

export interface EpicImportItemRow {
  slug: string
  name: string
  status: string
  action: EpicItemAction
  incoming_updated_at: string | null
  local_updated_at: string | null
  local_newer: boolean
}

export interface EpicImportFeatureRow extends EpicImportItemRow {
  blocked_by_runs: string[]
}

export interface EpicImportQuestRow extends EpicImportItemRow {
  local_referenced_by: string[]
}

export interface EpicImportPreviewData {
  mode: 'preview'
  encrypted: boolean
  content: ['epic']
  epic: { slug: string; name: string; action: 'create' | 'update'; local: { name: string | null; status: string | null } | null }
  features: EpicImportFeatureRow[]
  quests: EpicImportQuestRow[]
  blocked_by_runs: { feature: string; run_id: string }[]
}

export type ImportPreviewData = KnowledgeImportPreviewData | EpicImportPreviewData

export interface EpicExportItemSummary {
  slug: string
  files: number
  bytes: number
}

export interface EpicExportData {
  out: string
  content: ['epic']
  epic: { slug: string; name: string }
  features: EpicExportItemSummary[]
  quests: (EpicExportItemSummary & { required_by: string[] })[]
  quests_added: string[]
  depends_on_not_selected: { feature: string; depends_on: string[] }[]
  skipped_files: { path: string; reason: string }[]
  bytes_uncompressed: number
  warnings: string[]
  encrypted: boolean
  password: string | null
}

export interface EpicImportApplyExtra {
  features: Record<string, 'added' | 'replaced'>
  quests: Record<string, 'added' | 'replaced'>
  local_features_updated: string[]
  back_refs_removed: { quest: string; feature: string }[]
  warnings: string[]
  hint: string | null
}

export type ImportItemStatus = 'added' | 'replaced' | 'unchanged' | 'skipped' | 'blocked'

export interface ImportApplyExtra {
  integrations: Record<string, ImportItemStatus>
  blocked_by: Record<string, string[]>
  planning: 'replaced' | 'skipped' | null
  embeddings_dirty: number
  unresolved_locally: string[]
  hint: string | null
}

export interface ImportPartialFailure {
  committed: { projects: string[]; integrations: string[]; planning: boolean }
  failed: { kind: string; id: string; message: string }
  not_applied: { projects: string[]; integrations: string[]; planning: boolean }
}
