// Types of the `cli.*` bridge, shared by the main process, preload and renderer; no fs or electron imports.
// `CliResult` and `QueryResult` are the same generic shapes for every verb, not one shape per verb.

import type { ExportArgs, ImportApplyArgs, ImportPreviewArgs } from './bundle'
import type { TestConfig } from './knowledge'

// The `code` of a failed call, read from the CLI's stdout rather than its exit code. `PARSE_ERROR` and
// `SPAWN_TIMEOUT` are the app's own, for unreadable output and a hung process.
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

/** Every `cli.mutate` call resolves to this; it never throws. */
export interface CliResult {
  ok: boolean
  verb: string
  /** Success only: `post_cascade.statuses`. */
  statuses?: Record<string, string>
  /** Success only: `post_cascade.files_touched`. */
  filesTouched?: string[]
  /** Any other `post_cascade` keys, such as the `SwitchResult` fields of a branch switch. */
  extra?: Record<string, unknown>
  code?: CliErrorCode
  message?: string
  details?: CliErrorDetails
  /** Set when the installed CLI lacks the verb, so the UI can disable the action instead of showing an error. */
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
   * Unless true, the mode is forced to `keyword`: the other modes take seconds per call, too slow for typeahead.
   */
  allowDeepSearch?: boolean
}

/** One `search` result. `entity_type`, `epic` and `slug` are null for knowledge documents. */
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

/** Never a throw: a failure is `ok:false` with empty `results`. */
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

/** Kept apart from `CliResult`, so a validation report is never read as the outcome of a write. */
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

// argv is built from these typed args only, never from a shell string.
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

export interface BacklogAddArgs {
  project: string
  item: { title: string; type: string; impact: string; description?: string; consequence?: string; place?: { path: string; line?: number } }
  /** File it although the CLI knows the problem already. */
  asNew?: boolean
}

export interface BacklogChangeArgs {
  item: string
  type?: string
  impact?: string
  title?: string
  description?: string
  /** Items that this one points to as maybe the same and that are different. */
  notSameAs?: string[]
}

export interface BacklogDismissArgs {
  items: string[]
  reason: string
}

export interface BacklogCloseArgs {
  items: string[]
  commit?: string
  note?: string
}

export interface BacklogReopenArgs {
  items: string[]
  note?: string
}

export interface BacklogMergeArgs {
  item: string
  into: string
}

export interface BacklogUnmergeArgs {
  item: string
}

export interface BacklogMarkdownArgs {
  project: string
  items: string[]
  /** The save dialog has asked already before it replaces a file. */
  out: string
  withVulnerabilities?: boolean
}

/** A list is pasted, chosen on this computer, or dropped from somewhere that gives no path. */
export type BacklogListSource = { text: string } | { path: string } | { bytes: Uint8Array }

export interface BacklogCompareArgs {
  project: string
  from: string
  /** The file's name, only shown. */
  name?: string
  list: BacklogListSource
  asFree?: boolean
}

export interface BacklogGatherArgs {
  project: string
  replace?: boolean
}

export interface BacklogProposalArgs {
  project: string
  proposal: string
}

export interface BacklogDecision {
  /** The entry of a comparison or the group of a first fill. */
  entry?: number
  group?: string
  /** Null takes a choice back. */
  do: string | null
  impact?: string
  item?: string
  reason?: string
}

export interface BacklogDecideArgs extends BacklogProposalArgs {
  /** The revision that the user saw. */
  revision: number
  decisions: BacklogDecision[]
}

export interface BacklogAcceptArgs extends BacklogProposalArgs {
  revision: number
  entries?: number[]
  preview?: boolean
}

export interface BacklogAnswerArgs extends BacklogProposalArgs {
  out: string
}

/** The keys are display names; `verbMap.ts` maps each to the real argv, and probes the CLI for availability. */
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
  backlogAdd: BacklogAddArgs
  backlogChange: BacklogChangeArgs
  backlogDismiss: BacklogDismissArgs
  backlogClose: BacklogCloseArgs
  backlogReopen: BacklogReopenArgs
  backlogMerge: BacklogMergeArgs
  backlogUnmerge: BacklogUnmergeArgs
  backlogMarkdown: BacklogMarkdownArgs
  backlogCompare: BacklogCompareArgs
  backlogGather: BacklogGatherArgs
  backlogDecide: BacklogDecideArgs
  backlogAccept: BacklogAcceptArgs
  backlogDiscard: BacklogProposalArgs
  backlogAnswer: BacklogAnswerArgs
}

export type CliMutateVerb = keyof CliMutateArgsMap

/** One verb's probe result from `cli.capabilities()`. */
export interface VerbCapabilityEntry {
  /** The hook this entry backs; documentation only. */
  hook: string
  verb: string
  /** A note on what the verb needs from the CLI; `available` (a live `--help` probe) is what counts. */
  d1Dependency: string
  available: boolean
}

export type VerbCapabilityMap = Record<string, VerbCapabilityEntry>

/** The `window.cfab.cli` surface. */
export interface CliApi {
  mutate<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): Promise<CliResult>
  query(q: string, opts?: CliQueryOpts): Promise<QueryResult>
  listBranches(): Promise<BranchInfo[]>
  capabilities(): Promise<VerbCapabilityMap>
  /** Native directory picker; resolves `null` when the user cancels. */
  pickDirectory(opts?: PickDirectoryOptions): Promise<string | null>
  pickSaveFile(opts?: PickFileOptions): Promise<string | null>
  pickOpenFile(opts?: PickFileOptions): Promise<string | null>
  /** In bytes; null when it cannot be read. */
  fileSize(path: string): Promise<number | null>
  configShow(): Promise<ConfigShowResult>
  configSetRoots(roots: string[]): Promise<CliResult>
  configSetOverride(projectId: string, path: string): Promise<CliResult>
}
