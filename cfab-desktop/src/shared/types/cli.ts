// CLI Invoker domain types (RD d5-cli-invoker R1/R2/R3/R5/R9). Single-sourced
// between the main-process CliInvoker/envelope/verbMap/cliHandlers, the
// preload bridge, and the renderer -- imported by every later step in this
// feature (spawn, parser, queue, verb map, IPC handlers, harness) so nothing
// downstream is built against a moving target (plan step 1). Contains no
// fs/electron imports so it bundles cleanly in every process, matching the
// `src/shared/types/*.ts` convention D:3/D:4 already established.
//
// `CliResult`/`QueryResult` are this invoker's OWN generic result shapes for
// the `cli.mutate`/`cli.query` channels (RD R2/R3 Acceptance Criteria:
// "success -> CliResult{ok:true}... every error class -> a typed
// CliResult{ok:false, code, message, details?}") -- NOT the per-verb axios
// response shapes `cfab-ui`'s `[MUT]` hooks return today. A later feature's
// re-implemented hook (RD "re-implement, never import") adapts this generic
// result into whatever shape it still promises its own callers; that
// adaptation is out of scope for this backend-only feature.

import type { ExportArgs, ImportApplyArgs, ImportPreviewArgs } from './bundle'
import type { TestConfig } from './knowledge'

// ---------------------------------------------------------------------
// Error taxonomy (RD R3) -- the `error.code` values the envelope's error
// path can carry, read from stdout, never inferred from raw exit code alone.
// `USAGE_ERROR` covers the CLI's own structured Click-usage-error envelope
// AND (in the non-JSON-stdout stderr-text fallback the RD's Notes also
// mandate detecting) this invoker's equivalent classification for an older
// binary that hasn't hardened that path yet. `PARSE_ERROR`/`SPAWN_TIMEOUT`
// are this invoker's OWN classes -- never emitted by the CLI itself -- for a
// parse failure (R2/R3: "handled error class, never an unhandled throw") and
// a hung child process (R4's anti-wedge guarantee) respectively.
// ---------------------------------------------------------------------
export type CliErrorCode =
  | 'VALIDATION_ERROR'
  | 'PRECONDITION_ERROR'
  | 'IO_ERROR'
  | 'UNKNOWN_VERB'
  | 'LOCK_TIMEOUT'
  | 'INTEGRITY_ERROR'
  | 'USAGE_ERROR'
  | 'PARSE_ERROR'
  | 'SPAWN_TIMEOUT'

export type CliErrorDetails = Record<string, unknown>

/**
 * The one typed result every `cli.mutate` call resolves to (RD R2/R3) --
 * the parsed `post_cascade` success shape flattened onto the envelope's
 * `{ok,verb}` preamble, or every error class mapped uniformly. Never a
 * throw (R3/R8): every outcome, including a parse failure or an
 * unavailable verb, is one of these. `unavailable:true` marks the graceful
 * "verb not yet shipped" degradation (R5) so the renderer can pre-disable
 * the affordance rather than show a scary error.
 */
export interface CliResult {
  ok: boolean
  verb: string
  /** Present only on success (`ok:true`) -- `post_cascade.statuses`. */
  statuses?: Record<string, string>
  /** Present only on success (`ok:true`) -- `post_cascade.files_touched`. */
  filesTouched?: string[]
  /** Any additional `post_cascade` keys beyond `statuses`/`files_touched` (e.g. a branch-switch's `SwitchResult` fields, passed via `extra=`). */
  extra?: Record<string, unknown>
  /** Present only on failure (`ok:false`). */
  code?: CliErrorCode
  message?: string
  details?: CliErrorDetails
  /** `true` only for the `UNKNOWN_VERB` graceful-degradation case (R5). */
  unavailable?: boolean
  /** The `data` payload of a verb that answers with a data envelope (`export`, `import preview`). */
  data?: unknown
}

export type CliQueryMode = 'keyword' | 'semantic' | 'hybrid' | 'auto'

export type CliQueryDocType = 'code-map' | 'system' | 'integration' | 'overview' | 'tech-stack'

export type CliQueryEntityType = 'epic' | 'quest' | 'feature'

export interface CliQueryOpts {
  mode?: CliQueryMode
  project?: string
  docType?: CliQueryDocType
  entityType?: CliQueryEntityType
  limit?: number
  /**
   * Hard typeahead gate (RD R6): omitted/`false` FORCES `--mode keyword`
   * inside the invoker regardless of `mode` above -- a typeahead call site
   * structurally cannot reach `semantic`/`hybrid` (~3.6s/spawn) no matter
   * what it passes. Only an explicit, non-typeahead "deep search"
   * affordance sets this `true` to let `mode` take effect.
   */
  allowDeepSearch?: boolean
}

/** One `search` result row (RD R2 -- `search`'s compact `results[]`). `entityType`/`epic`/`slug` are populated only for planning-entity rows; knowledge documents carry them `null`. */
export interface QueryResultItem {
  path: string
  project_id: string
  project_path: string
  doc_type: string | null
  entity_type: CliQueryEntityType | null
  epic: string | null
  slug: string | null
  title: string
  source_path: string
  snippet: string
  score: number
}

/**
 * `cli.query`'s typed result (RD R2) -- the parsed compact single-line
 * `results` shape. Never a throw: a parse failure or error class still
 * resolves this shape with `ok:false` + the usual error fields, `results:[]`.
 */
export interface QueryResult {
  ok: boolean
  verb: string
  query: string
  mode: CliQueryMode
  result_count: number
  results: QueryResultItem[]
  degraded?: boolean
  degraded_reason?: string
  code?: CliErrorCode
  message?: string
  details?: CliErrorDetails
}

/**
 * `validate`'s typed result (RD R2/R7) -- the parsed `result{issues[]}`
 * shape, kept distinct from `CliResult` (a write result) so the
 * validate-diff-not-gate rule (R7) can never be confused with a mutation's
 * own success/failure.
 */
export interface ValidateResult {
  ok: boolean
  verb: string
  clean: boolean
  issues: string[]
  code?: CliErrorCode
  message?: string
}

// `branch list` emits these as a flat array and never sends `size_bytes`; the invoker fills it with null.
export interface BranchInfo {
  name: string
  created_at: string
  description: string | null
  is_active: boolean
  size_bytes: number | null
}

export interface SwitchResult {
  previous_branch: string
  current_branch: string
  fts_status: string
  vector_status: string
  mcp_restart_required: boolean
}

// ---------------------------------------------------------------------
// Per-verb typed args (RD R1/R5) -- argv is built from these ONLY, never a
// shell string (handoff §9). Field names match the verb map's normative
// table; `verbMap.ts` (main-process only) owns turning these into concrete
// argv tokens.
// ---------------------------------------------------------------------
export interface EpicSlugArgs {
  slug: string
}

export interface FeatureRefArgs {
  epicSlug: string
  featureSlug: string
}

export interface QuestRefArgs {
  epicSlug: string
  questSlug: string
}

export interface MarkExecutedArgs {
  epicSlug: string
  featureSlug: string
}

export interface BranchSwitchArgs {
  name: string
  /** `--force`: proceed even if the current branch has an in-flight factory run. */
  force?: boolean
}

export interface BranchCreateArgs {
  name: string
  description?: string
  /** `--empty`: create an empty scaffold instead of forking the active branch. */
  empty?: boolean
}

export interface BranchNameArgs {
  name: string
}

export interface BranchRenameArgs {
  oldName: string
  newName: string
}

export interface RunCancelCleanupArgs {
  runId: string
  /** `--keep-worktree`: skip worktree removal (debugging). */
  keepWorktree?: boolean
}

export interface RunCleanupArgs extends RunCancelCleanupArgs {
  /** `--force`: delete the run whatever its status or review state. */
  force?: boolean
}

export interface ConfigOverrideSetArgs {
  projectId: string
  /** Absolute directory the project should resolve to on this machine. */
  path: string
}

export interface ConfigProjectRootsSetArgs {
  /** The full ordered root list; replaces whatever is configured. */
  roots: string[]
}

/** `cfab config show`'s `data` -- the machine-local config, which lives outside the store. */
export interface ConfigShowData {
  config_path: string
  exists: boolean
  project_roots: string[]
  effective_roots: string[]
  overrides: Record<string, string>
  warnings: string[]
}

/** `cli.configShow()`'s result -- never a throw; `ok:false` carries the CLI error class. */
export interface ConfigShowResult {
  ok: boolean
  verb: string
  data: ConfigShowData | null
  code?: CliErrorCode
  message?: string
}

/** Options for the native save/open file dialogs (`cli.pickSaveFile` / `cli.pickOpenFile`). */
export interface PickFileOptions {
  title?: string
  defaultPath?: string
  filters?: { name: string; extensions: string[] }[]
}

export interface PickDirectoryOptions {
  title?: string
  defaultPath?: string
}

export interface TestConfigSetArgs {
  projectId: string
  config: TestConfig
  /** `--base-token`: the token of the view the edit started from; the CLI refuses the write when the file has changed since. */
  baseToken?: string
}

/**
 * The normative verb→args map (RD R5's "coordination artifact between D:5
 * (caller) and D:1 (builder)"). String-literal verb names document the
 * verb conceptually (matching the RD's own table); `verbMap.ts` maps each
 * to the REAL installed-binary argv tokens (which may differ from this
 * display name for a nested Click group, e.g. `'branch switch'` ->
 * `['branch','switch',...]`) -- the runtime capability probe is always the
 * source of truth for availability, never this map's mere existence.
 */
export interface CliMutateArgsMap {
  'archive-epic': EpicSlugArgs
  'unarchive-epic': EpicSlugArgs
  'delete-epic': EpicSlugArgs
  'archive-feature': FeatureRefArgs
  'unarchive-feature': FeatureRefArgs
  'archive-quest': QuestRefArgs
  'unarchive-quest': QuestRefArgs
  'mark-executed': MarkExecutedArgs
  'branch switch': BranchSwitchArgs
  'branch create': BranchCreateArgs
  'branch delete': BranchNameArgs
  'branch rename': BranchRenameArgs
  'run cancel': RunCancelCleanupArgs
  'run cleanup': RunCleanupArgs
  'testconfig set': TestConfigSetArgs
  'config override set': ConfigOverrideSetArgs
  'config project-roots set': ConfigProjectRootsSetArgs
  export: ExportArgs
  'import preview': ImportPreviewArgs
  'import apply': ImportApplyArgs
}

export type CliMutateVerb = keyof CliMutateArgsMap

/** `cli.capabilities()`'s per-verb probe result (RD R5). Keyed by the same display verb name used in `CliMutateArgsMap` plus the two `cli.listBranches` read verbs. */
export interface VerbCapabilityEntry {
  /** The `[MUT]` hook (or read hook) this entry backs -- documentation only. */
  hook: string
  verb: string
  /** Authoring-time D:1 dependency note (RD R5) -- NEVER the runtime source of truth; `available` below (the live `--help` probe) is. */
  d1Dependency: string
  available: boolean
}

export type VerbCapabilityMap = Record<string, VerbCapabilityEntry>

/**
 * The full `window.cfab.cli.*` surface (RD R5 IPC surface table). Every
 * method is typed against this single-sourced module on both the preload
 * (`ipcRenderer.invoke` pass-through) and main (`ipcMain.handle`) sides --
 * a wrong arg/return shape fails the build on both.
 */
export interface CliApi {
  mutate<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): Promise<CliResult>
  query(q: string, opts?: CliQueryOpts): Promise<QueryResult>
  listBranches(): Promise<BranchInfo[]>
  capabilities(): Promise<VerbCapabilityMap>
  /** Native directory picker; resolves `null` when the user cancels. */
  pickDirectory(opts?: PickDirectoryOptions): Promise<string | null>
  pickSaveFile(opts?: PickFileOptions): Promise<string | null>
  pickOpenFile(opts?: PickFileOptions): Promise<string | null>
  configShow(): Promise<ConfigShowResult>
  configSetRoots(roots: string[]): Promise<CliResult>
  configSetOverride(projectId: string, path: string): Promise<CliResult>
}
