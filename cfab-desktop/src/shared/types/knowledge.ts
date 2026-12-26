// Knowledge-domain types (RD R1 -- d3-store-read-layer). Adopted verbatim
// from the ui-port-inventory grail's Type Contract (cross-checked against
// `cfab-ui/frontend/src/types/knowledge.ts`), plus one documented additive
// field: `ProjectSummary.component_count` (D:10 Wave-3 finding). Everything
// else below is transcribed unchanged -- this is a starting interface set,
// not a re-model. Lives in `src/shared/` so both the main-process loaders and
// the renderer's future read hooks type-check against one source.

export interface ProjectSummary {
  id: string
  display_name: string
  path: string
  branch: string
  indexed_at: string | null
  status: string
  git_commit: string | null
  /**
   * Additive field (D:10, Wave 3 RD finding) -- not part of the grail's
   * transcribed contract. `getProjects` populates this from each project's
   * `index.json` `components[]` length. `0` or absent is a valid value (a
   * component-less project); the D:10 knowledge-graph falls back to a
   * uniform node size in that case -- emitting it is correct, not an error.
   */
  component_count?: number
  /** Additive: the registry entry's `archived` flag; absent means not archived. */
  archived?: boolean
}

export interface ProjectListResponse {
  projects: ProjectSummary[]
}

export interface ComponentInfo {
  name: string
  type: string
  technology: string
  description: string
}

export interface SystemInfo {
  slug: string
  name: string
  description: string
  entry_points: string[]
}

export interface Project {
  id: string
  name: string
  description: string
  /** The resolved source directory, or `''` when unresolved -- kept for consumers that predate `resolvedPath`. */
  path: string
  /** Repo folder name from the shared registry (machine-independent). */
  folder: string
  /** Source directory on this machine via the CLI resolver; `null` when not found locally. */
  resolvedPath: string | null
  /** How the CLI resolved it: `override`, `legacy_absolute`, `root:<root>` or `unresolved`. */
  pathSource: string
  /** Whether `resolvedPath` is a directory on disk; an override or legacy path can outlive a moved repo. */
  pathExists: boolean
  branch: string
  indexed_at: string | null
  entry_point: string
  overview: string
  tech_stack: string
  components: ComponentInfo[]
  systems: SystemInfo[]
  files: string[]
}

export interface CodeMapNode {
  name: string
  path: string
  has_content: boolean
  children: CodeMapNode[]
}

export interface CodeMapTreeResponse {
  project_id: string
  tree: CodeMapNode
}

export interface DocumentResponse {
  path: string
  content: string
  exists: boolean
}

export interface SystemDocument {
  slug: string
  name: string
  description: string
  entry_points: string[]
  content: string
}

export interface Integration {
  id: string
  name: string
  description: string
  type: string
  projects: string[]
  documented_at: string | null
  status: string
}

export interface IntegrationListResponse {
  integrations: Integration[]
}

export interface IntegrationDetail extends Integration {
  content: string
}

export type StalenessStatus = 'up_to_date' | 'stale' | 'broken' | 'unknown' | 'not_indexed'

export interface SystemStaleness {
  slug: string
  name: string
  status: StalenessStatus
  indexed_commit: string | null
  commits_behind: number | null
  changed_entry_points: string[]
}

export interface StalenessResponse {
  project_id: string
  status: StalenessStatus
  commits_behind: number | null
  current_head: string | null
  indexed_commit: string | null
  stale_system_count: number
  total_system_count: number
  systems: SystemStaleness[]
  error: string | null
  checked_at: string
}

/** One check as the CLI requires it; any other key inside it is carried through untouched. */
export interface TestCheckConfig {
  enabled: boolean
  instructions: string
  [key: string]: unknown
}

/** A test environment: placeholders in the deploy and e2e instructions resolve against its `values`. */
export interface TestTrackConfig {
  id: string
  label: string
  values: Record<string, string>
  [key: string]: unknown
}

/** A file placed into the worktree for the testing phase. `source` is never resolved or read by the desktop. */
export interface TestFileEntry {
  source: string
  dest: string
  [key: string]: unknown
}

/**
 * A project's `test-config.json` as written on disk. The checks are `unknown` at this edge, because a
 * hand-edited file can carry anything, and are narrowed by the test-config model; unknown keys pass through.
 */
export interface TestConfig {
  version?: unknown
  lint?: unknown
  type_check?: unknown
  unit_tests?: unknown
  deploy?: unknown
  smoke_test?: unknown
  e2e?: unknown
  manual?: unknown
  tracks?: TestTrackConfig[]
  files?: TestFileEntry[]
  [key: string]: unknown
}

/** The CLI's summary of whether a run of this project gets a testing phase. */
export interface TestConfigTesting {
  applies: boolean
  reason: string | null
  verdict?: string
  tracks?: Array<{ id: string; label: string }>
  deploy_enabled?: boolean
}

/**
 * `cfab show test-config <project>` as returned, or `state: 'unavailable'` with the error when the CLI
 * call failed. `token` is the base token a save must send; `config` is `null` for a missing or invalid file.
 */
export interface TestConfigView {
  project_id: string
  state: 'configured' | 'not_configured' | 'missing' | 'invalid' | 'unavailable' | (string & {})
  token: string | null
  config: TestConfig | null
  testing: TestConfigTesting | null
  error: string | null
}

/**
 * `resolveSourceRoot(projectId)` result (RD R4) -- the one StoreReader read
 * that reaches outside `~/.cfab`, delegating to CLI C5
 * (`cfab project path <id>`). Mirrors the CLI's `{project_id, path, branch,
 * exists}` envelope `data` shape verbatim; `exists:false` (never a throw) is
 * the clean not-found result for an unknown project.
 */
export interface ProjectPathResolution {
  project_id: string
  /** Absolute source directory, or `null` when the project is not found on this machine. */
  path: string | null
  branch: string
  exists: boolean
  folder?: string
  source?: string
}
