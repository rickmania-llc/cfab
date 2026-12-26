// Code-domain types (RD d13-code-panels). Mirrors the `src/shared/types/*.ts`
// convention D:3/D:4/D:5 already established -- single-sourced between the
// main-process readers/loader (`src/main/code/*`) and the renderer's panels
// (`src/renderer/code/*`), imported `type`-only wherever a runtime value
// isn't needed. No fs/electron/node imports -- these are plain data shapes,
// safe to bundle in every process.

// ---------------------------------------------------------------------
// Source-root model (R1 FileTree + R2 code-viewer) -- backs
// `source.listDir`/`source.readFile` (`sourceRootReader.ts`).
// ---------------------------------------------------------------------

/** One `source.listDir` row -- a direct child of the listed directory. `path` is root-relative, forward-slash joined regardless of host OS (mirrors every other store-relative path convention in this app). */
export interface SourceEntry {
  name: string
  path: string
  isDirectory: boolean
}

/** `source.readFile`'s result -- mirrors `store.readArtifact`'s own `{content, exists}` shape (RD R2/R3 precedent): `exists:false` (never a throw) is the clean not-found/out-of-scope result. */
export interface SourceFileReadResult {
  content: string
  exists: boolean
}

// ---------------------------------------------------------------------
// Diff-artifact model (R3 diff-viewer + R4 loader) -- backs
// `diff.loadArtifact` (`diffArtifactLoader.ts`).
// ---------------------------------------------------------------------

/** A per-file diff entry's reconstruction status (RD R4 Models & Data). */
export type DiffEntryStatus = 'added' | 'deleted' | 'modified' | 'renamed' | 'binary'

/**
 * A lightweight per-file summary (RD R4) -- `path` + reconstruction `status`
 * only, no reconstructed text. This is what `diff.loadArtifact` returns for
 * the multi-file selector: parsing the wrapped patch is cheap, but the heavy
 * `(original, modified)` reconstruction (which may spawn `git show`) is
 * deferred to a per-file, on-demand fetch (`diff.reconstructFile`) so opening
 * a 44-file artifact never reconstructs every file -- and never spawns ~88
 * concurrent `git show` -- up front, when the diff editor only ever displays
 * one file at a time. See the plan's Performance note ("keep the step-4 loader
 * per-file lazy where practical rather than eagerly reconstructing every file
 * in a 44-file artifact up front").
 */
export interface DiffFileSummary {
  path: string
  status: DiffEntryStatus
}

/**
 * One per-file `(original, modified)` full-text pair, reconstructed by the
 * loader (RD R4's "Return shape"). `original`/`modified` are always plain
 * strings (never fs handles) -- empty string for the non-existent side of an
 * add/delete, and for a `binary` entry (no text reconstruction attempted).
 * `truncated` is set when the loader capped an oversized reconstructed text
 * before it ever reaches Monaco's own `maxFileSize`/`maxComputationTime`
 * guards (R3).
 */
export interface DiffFileEntry {
  path: string
  original: string
  modified: string
  status: DiffEntryStatus
  truncated?: boolean
}

/** The artifact's own metadata block (RD R4: `Run`/`Range`/`Project`). Populated best-effort -- an absent/malformed header degrades to empty strings, never a throw. */
export interface DiffArtifactMeta {
  run: string
  range: string
  project: string
}

/**
 * `diff.loadArtifact`'s return shape (RD R4). `files` are lightweight
 * summaries (`path` + `status`) -- the per-file `(original, modified)` text
 * pairs are reconstructed lazily, on demand, via `diff.reconstructFile` (see
 * `DiffFileSummary`). Top-level `degraded` here is now the ARTIFACT-level
 * signal only -- an unreadable/unparseable wrapper (missing fence, out-of-
 * scope or missing artifact) that yields no usable file list. Per-FILE
 * reconstruction degradation ("could not reconstruct diff -- showing patch")
 * is reported per file by `DiffFileReconstruction.degraded`, since a file is
 * only reconstructed when it is selected.
 */
export interface DiffLoadResult {
  files: DiffFileSummary[]
  meta: DiffArtifactMeta
  degraded?: boolean
}

/**
 * `diff.reconstructFile`'s return shape -- the reconstructed `(original,
 * modified)` pair for ONE file, looked up by its `path` (the summary's own
 * `displayPath`) within the artifact. `entry` is `null` when no file with
 * that `path` exists in the artifact (or the artifact itself could not be
 * read/parsed). `degraded` is set when that single file fell all the way
 * through to the loader's raw-patch fallback (no git base resolved, no hunk-
 * replay base either) -- the per-file analogue of the old top-level flag.
 */
export interface DiffFileReconstruction {
  entry: DiffFileEntry | null
  degraded: boolean
}
