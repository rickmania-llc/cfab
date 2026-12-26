// The store path-convention constants (RD d8-shared-primitives R4 Notes;
// FRD Resolved Decision #6). A single source of truth for the on-disk
// directory/file-name vocabulary (`planning`, `quests`, `shards`, `features`,
// `rds`, `plans`, `factory-runs`, `knowledge`, `projects`, `systems`,
// `code-map`, `integrations`, the report filenames) so `resolveEntityRef.ts`
// (path -> entity, this feature) and D:3's `src/main/store/pathResolver.ts`
// (entity -> path) never drift on a bare string literal.
//
// RECONCILIATION NOTE (plan step 1 / R4 Notes -- "the recommendation is
// explicitly flagged to D:3 if not"): D:3 was "planned, not executed" when
// this RD was authored, so its Notes recommended introducing this module
// before D:3 built its own literal-string path logic. By this feature's
// actual implementation time, D:3 has already executed and
// `src/main/store/pathResolver.ts` already ships its own inline `join(...)`
// calls (verified against, below) without importing this module -- main-
// process code retrofitting onto a `src/shared/` module is a D:3-owned
// change, out of this feature's scope ("this feature builds the primitives
// only"). This module is still introduced here, verified string-for-string
// against the executed `pathResolver.ts`, so `resolveEntityRef` has one
// governed place to read the convention from; a follow-up on D:3 should
// import from here instead of re-deriving the same literals, at which point
// the two directions provably cannot drift.
//
// Pure string constants only -- no I/O, safe for main, preload, and
// renderer alike.

export const PLANNING_DIRNAME = 'planning'
export const KNOWLEDGE_DIRNAME = 'knowledge'
export const FACTORY_DIRNAME = 'factory'

export const EPICS_SEGMENT = 'epics'
export const QUESTS_SEGMENT = 'quests'
export const SHARDS_SEGMENT = 'shards'
export const FEATURES_SEGMENT = 'features'
export const RDS_SEGMENT = 'rds'
export const PLANS_SEGMENT = 'plans'
export const FACTORY_RUNS_SEGMENT = 'factory-runs'

export const PROJECTS_SEGMENT = 'projects'
export const SYSTEMS_SEGMENT = 'systems'
export const CODE_MAP_SEGMENT = 'code-map'
export const INTEGRATIONS_SEGMENT = 'integrations'
export const ROADMAPS_SEGMENT = 'roadmaps'
export const ROADMAP_DOCS_SEGMENT = 'docs'

export const EPIC_JSON_FILENAME = 'epic.json'
export const EPIC_DESCRIPTION_FILENAME = 'description.md'
export const QUEST_JSON_FILENAME = 'quest.json'
export const QUEST_GOAL_FILENAME = 'goal.md'
export const QUEST_GRAIL_FILENAME = 'grail.md'
export const FEATURE_JSON_FILENAME = 'feature.json'
export const FEATURE_FRD_FILENAME = 'frd.md'
export const PROJECT_OVERVIEW_FILENAME = 'overview.md'
export const PROJECT_TECH_STACK_FILENAME = 'tech-stack.md'
export const CODE_MAP_INDEX_FILENAME = 'index.md'
export const ROADMAP_JSON_FILENAME = 'roadmap.json'

/**
 * Report artifact filename <-> `ReportType` mapping (RD R4 table's "report"
 * row) -- the exact inverse of D:3 `pathResolver.ts`'s `REPORT_FILENAMES`.
 * `diff` is the one report type whose on-disk name (`DIFF.md`) doesn't match
 * its `reportType` key, carried over verbatim from that module's own comment.
 */
export const REPORT_FILENAME_TO_TYPE: Readonly<Record<string, 'qc-report' | 'triage-report' | 'e2e' | 'diff'>> = {
  'qc-report.md': 'qc-report',
  'triage-report.md': 'triage-report',
  'e2e.md': 'e2e',
  'DIFF.md': 'diff'
}
