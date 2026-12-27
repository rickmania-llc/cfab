// Source tree and diff artifact shapes, shared by the main readers and the renderer panels. Plain data only.

/** A direct child of the listed directory. `path` is root-relative with forward slashes on every OS. */
export interface SourceEntry {
  name: string
  path: string
  isDirectory: boolean
}

/** `exists:false` covers not found and outside the root. */
export interface SourceFileReadResult {
  content: string
  exists: boolean
}

export type DiffEntryStatus = 'added' | 'deleted' | 'modified' | 'renamed' | 'binary'

/**
 * No file text: rebuilding it can spawn `git show`, so it is done per selected file (`diff.reconstructFile`)
 * rather than for every file of a large diff up front.
 */
export interface DiffFileSummary {
  path: string
  status: DiffEntryStatus
}

/**
 * The missing side of an add or delete, and both sides of a `binary` entry, are empty strings. `truncated`
 * means the loader capped an oversized text.
 */
export interface DiffFileEntry {
  path: string
  original: string
  modified: string
  status: DiffEntryStatus
  truncated?: boolean
}

/** The artifact's header; a missing or malformed field is an empty string. */
export interface DiffArtifactMeta {
  run: string
  range: string
  project: string
}

/** `degraded` means the artifact itself could not be read or parsed into a file list. */
export interface DiffLoadResult {
  files: DiffFileSummary[]
  meta: DiffArtifactMeta
  degraded?: boolean
}

/**
 * `entry` is null when the artifact has no such path or cannot be read. `degraded` means this file could only
 * be shown as its raw patch.
 */
export interface DiffFileReconstruction {
  entry: DiffFileEntry | null
  degraded: boolean
}
