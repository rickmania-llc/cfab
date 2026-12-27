// Raw payloads of `context status` and `context overview --with-staleness`, with the CLI's own field names.
// `loaders/knowledge.ts` maps them to the app's types; they do not cross to the renderer as they are.

/** One entry of `context status`'s `data.knowledge.projects[]`: freshness per project. */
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

/** `entry_points` sits in this object, not on the system entry; changed files come only as a count, not as paths. */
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
