// Directory and file names of the store. `src/main/store/pathResolver.ts` builds the same paths from its own
// literals, so a change here must be made there too.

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

/** The reverse of `REPORT_FILENAMES` in `src/main/store/pathResolver.ts`. */
export const REPORT_FILENAME_TO_TYPE: Readonly<Record<string, 'qc-report' | 'triage-report' | 'e2e' | 'diff'>> = {
  'qc-report.md': 'qc-report',
  'triage-report.md': 'triage-report',
  'e2e.md': 'e2e',
  'DIFF.md': 'diff'
}
