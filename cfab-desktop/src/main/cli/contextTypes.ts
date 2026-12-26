// Raw `context status` / `context overview --with-staleness` payload
// shapes (R-C1, d16-desktop-punch-list) -- field names verbatim against the
// installed `cfab` CLI (`cfab_cli/views/context_views/cmd.py`,
// `views/freshness.py`'s `FreshnessResult`), NOT the app-side
// `StalenessResponse` contract (`shared/types/knowledge.ts`) -- mapping
// between the two lives in `loaders/knowledge.ts`'s `getStaleness`. Kept
// main-only (never sent to the renderer as-is) since these are a raw CLI
// wire shape, not a cross-boundary IPC contract.

/** `context status`'s `data.knowledge.projects[]` entry -- `views/freshness.py`'s `FreshnessResult`, project-level only. */
export interface CliFreshnessResult {
  project_id: string
  path: string
  branch: string
  exists: boolean
  indexed_commit: string | null
  current_commit: string | null
  commits_behind: number | null
  status: 'up-to-date' | 'behind' | 'missing-repo' | 'no-commit' | 'error' | 'not-indexed'
}

export interface ContextStatusData {
  knowledge: {
    projects: CliFreshnessResult[]
    total_projects: number
  }
}

/** `context overview --with-staleness`'s per-system `staleness` object -- verified against a live `cfab context overview --with-staleness` run: `entry_points` lives INSIDE `staleness` (not on the parent system entry); there is no `commits_behind`, no changed-file PATH list (only a `changed_files` count). */
export interface CliSystemStaleness {
  project_id: string
  slug: string
  name: string
  indexed: string | null
  entry_points: string[]
  stale: boolean | null
  changed_files: number | null
  status: 'fresh' | 'stale' | 'unknown'
  reason: string | null
}

export interface CliOverviewSystem {
  project_id: string
  slug: string
  name: string
  staleness?: CliSystemStaleness
}

export interface ContextOverviewData {
  systems: CliOverviewSystem[]
}
