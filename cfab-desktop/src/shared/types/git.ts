// Read-only git views of a project source root. Every path here is root-relative with forward slashes, even when
// the root is a subdirectory of a larger repository.

/** M modified, A added, D deleted, R renamed, U untracked, C conflicted. */
export type GitChangeCode = 'M' | 'A' | 'D' | 'R' | 'U' | 'C'

export type GitErrorCode = 'not-allowed' | 'not-repo' | 'bad-ref' | 'unknown-ref' | 'timeout' | 'failed'

export interface GitFileChange {
  /** The new path for a rename. */
  path: string
  oldPath?: string
  code: GitChangeCode
  /** An untracked directory reported as one entry; everything under it is untracked too. */
  isDir?: boolean
}

export interface GitHead {
  branch: string | null
  oid: string | null
  detached: boolean
  /** A branch with no commits yet. */
  unborn: boolean
}

export type GitRepoInfo =
  | { kind: 'not-allowed' | 'not-repo' | 'git-unavailable' | 'unsafe'; reason?: string }
  | { kind: 'repo'; toplevel: string; prefix: string; isLinkedWorktree: boolean; head: GitHead }

export interface GitChangeList {
  ok: boolean
  error?: GitErrorCode
  changes: GitFileChange[]
  truncated: boolean
  /** Compare only: `null` when the two histories share no commit. */
  mergeBase?: string | null
  baseOid?: string
  headOid?: string
}

export interface GitBranchInfo {
  name: string
  oid: string
  isHead: boolean
  /** Set when the branch is checked out in a worktree, this one included. */
  worktreePath?: string
  subject: string
  author: string
  /** Unix seconds. */
  committedAt: number
  ahead?: number
  behind?: number
}

export interface GitBranchList {
  ok: boolean
  error?: GitErrorCode
  branches: GitBranchInfo[]
  /** The branch ahead/behind counts are measured against. */
  base?: string
  truncated: boolean
}

export interface GitBlob {
  exists: boolean
  content: string
  binary?: boolean
  tooLarge?: boolean
}

export interface GitFileComparison {
  ok: boolean
  error?: GitErrorCode
  mergeBase: string | null
  original: GitBlob
  modified: GitBlob
}

export interface GitPatch {
  ok: boolean
  error?: GitErrorCode
  text: string
  truncated: boolean
  mergeBase: string | null
  headOid?: string
}

export interface GitFileList {
  ok: boolean
  error?: GitErrorCode
  files: string[]
  truncated: boolean
}

/** Line numbers are 1-based in the newer file; a deletion sits after `start` (0 = before the first line). */
export interface GitLineChange {
  kind: 'added' | 'modified' | 'deleted'
  start: number
  end: number
}

export interface GitLineChangeResult {
  ok: boolean
  error?: GitErrorCode
  changes: GitLineChange[]
  /** The file is not tracked, so every line is new. */
  untracked?: boolean
}

export type GitDrift =
  | { status: 'ok'; count: number; ancestor: boolean }
  | { status: 'unknown-commit' }
  | { status: 'error'; error: GitErrorCode }

/** What `lineChanges` compares the file against; omitted means the working tree against HEAD. */
export interface GitLineChangeTarget {
  ref: string
  base?: string
}
