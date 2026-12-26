// The main-process diff-artifact loader (RD d13-code-panels R4) -- the
// feature's ONE piece of real complexity, and the only requirement testable
// by hand, in isolation, against real artifacts before any UI renders its
// output (per the plan's own sequencing). Turns the factory's `DIFF.md`
// markdown-wrapped unified-patch artifact into per-file `(original,
// modified)` full-text pairs Monaco's diff editor requires.
//
// Grounded against 13 real factory-run artifacts on disk (RD Technical
// Context / R4 Notes): a `# Factory Diff` heading, a `Run`/`Range`/`Project`
// metadata list, and a single fenced ` ```diff ` block of standard `git
// diff` output at 3-line context. Because 3-line context cannot yield full
// files, pure-patch reconstruction is complete ONLY for added files (full
// `+` body) and deleted files (full `-` body); for modified files (the
// common case) git-plumbing -- `git -C <project> show <ref>:<path>` against
// the header's `Range`/`Project` -- is the PRIMARY path in practice, not an
// edge fallback. Hunk-replay-onto-a-known-base is the fallback-of-the-
// fallback (when exactly one side resolves via git); a graceful per-file
// "could not reconstruct -- showing patch" degradation is the last resort
// (when neither side resolves at all).
//
// This is a NEW `child_process` spawn call site (`git show`), distinct from
// `src/main/cli/spawn.ts`'s `spawnCfab` (the app's sole gateway for
// spawning the `cfab` binary itself) -- sanctioned explicitly by the RD:
// "the only place fs + git + C5 access converge". Every spawn here is
// read-only (`git show`), argv-array (`shell:false`, never a shell string),
// and bounded by its own timeout -- it can never hang a `diff.loadArtifact`
// call forever.
import { spawn } from 'node:child_process'
import { isAbsolute, join } from 'node:path'
import { readArtifact } from '../store/readArtifact'
import { isSafeRelativePath } from '../store/readScope'
import type {
  DiffArtifactMeta,
  DiffEntryStatus,
  DiffFileEntry,
  DiffFileReconstruction,
  DiffFileSummary,
  DiffLoadResult
} from '../../shared/types/code'

/** Upper bound (ms) on one `git show <ref>:<path>` spawn -- generous for a local blob read, but never unbounded (a hung/missing `git` binary must still resolve, never wedge the whole `diff.loadArtifact` call). */
const GIT_SHOW_TIMEOUT_MS = 5000

/** Defensive cap on a single reconstructed side's size -- Monaco's own `maxFileSize`/`maxComputationTime` (R3) are the primary guard against a huge diff; this is a much coarser backstop against a truly pathological blob (e.g. a mis-detected non-text file) so the IPC payload itself never balloons unbounded. */
const MAX_RECONSTRUCTED_BYTES = 5 * 1024 * 1024

// ---------------------------------------------------------------------
// Markdown-wrapper + metadata extraction (RD R4 step 1/2) -- defensive by
// construction: a missing/renamed fence, absent `Range`/`Project`, or CRLF
// all degrade rather than throw.
// ---------------------------------------------------------------------

function parseHeader(content: string): DiffArtifactMeta {
  const runMatch = /-\s*\*\*Run:\*\*\s*`([^`]*)`/.exec(content)
  const rangeMatch = /-\s*\*\*Range:\*\*\s*`([^`]*)`/.exec(content)
  const projectMatch = /-\s*\*\*Project:\*\*\s*`([^`]*)`/.exec(content)
  return {
    run: runMatch?.[1]?.trim() ?? '',
    range: rangeMatch?.[1]?.trim() ?? '',
    project: projectMatch?.[1]?.trim() ?? ''
  }
}

/**
 * Extracts the raw unified-patch body. Prefers the fenced ` ```diff ` block
 * (the grounded, real format); tolerates a missing/renamed fence by falling
 * back to "everything from the first `diff --git ` marker onward" -- still
 * degrades (`degraded:true`), never throws, never returns a hard error for
 * a semi-informal wrapper deviation.
 */
function extractPatchBody(content: string): { patch: string; degraded: boolean } {
  const fence = /```diff\r?\n([\s\S]*?)\r?\n```/.exec(content)
  if (fence) return { patch: fence[1], degraded: false }
  const index = content.indexOf('diff --git ')
  if (index === -1) return { patch: '', degraded: true }
  return { patch: content.slice(index), degraded: true }
}

function splitRange(range: string): { baseRef?: string; headRef?: string } {
  const parts = range.split('...')
  if (parts.length !== 2) return {}
  const [base, head] = parts
  return { baseRef: base.trim() || undefined, headRef: head.trim() || undefined }
}

// ---------------------------------------------------------------------
// Unified-patch parsing (RD R4 step 3) -- per-file blocks -> hunks. Tolerant
// of `rename from`/`rename to`, `similarity index`, `Binary files ... differ`,
// and mode-change-only entries (unseen in the 13-artifact corpus, but git
// can emit all of them).
// ---------------------------------------------------------------------

interface HunkLine {
  type: ' ' | '+' | '-'
  text: string
}

interface Hunk {
  oldStart: number
  oldLines: number
  newStart: number
  newLines: number
  lines: HunkLine[]
}

interface ParsedFileBlock {
  /** From the block's own `--- a/<path>` line (`null` for `/dev/null` or when the line is absent -- see `headerOldPath`). */
  oldPath: string | null
  /** From the block's own `+++ b/<path>` line (`null` for `/dev/null` or when the line is absent). */
  newPath: string | null
  /**
   * Fallback paths parsed straight off the `diff --git a/<old> b/<new>`
   * header line itself. A genuinely EMPTY added/deleted file (a
   * `new file mode`/`deleted file mode` entry for a 0-byte blob, e.g. a
   * `.gitkeep`) gets NO `---`/`+++` lines and NO hunk at all -- verified by
   * hand against a real corpus artifact (empty `.gitkeep` placeholder
   * entries) during this step's manual verification pass -- so
   * `oldPath`/`newPath` alone
   * would leave `displayPath` empty for those blocks. These header-derived
   * paths are the fallback that keeps `displayPath` (and the git-plumbing
   * path arguments) correct even when `---`/`+++` are absent.
   */
  headerOldPath: string | null
  headerNewPath: string | null
  isAdded: boolean
  isDeleted: boolean
  isRenamed: boolean
  isBinary: boolean
  hunks: Hunk[]
}

/** Strips exactly one leading `a/`/`b/` segment (git's own default diff-path prefixing; the factory never runs with `--no-prefix`). */
function stripPrefix(rawPath: string): string {
  if (rawPath.startsWith('a/') || rawPath.startsWith('b/')) return rawPath.slice(2)
  return rawPath
}

const HUNK_HEADER_RE = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/
/** `diff --git a/<oldPath> b/<newPath>` -- a best-effort split on the FIRST literal `" b/"` (ambiguous only for a path that itself contains that exact substring, an accepted, documented imprecision for a defensive parser). */
const DIFF_GIT_HEADER_RE = /^diff --git a\/(.+?) b\/(.+)$/

function parsePatch(patch: string): ParsedFileBlock[] {
  const lines = patch.replace(/\r\n/g, '\n').split('\n')
  const blocks: ParsedFileBlock[] = []
  // `current`/`currentHunk` are mutated INLINE in the loop below (never via
  // a separate closure) so TypeScript's control-flow narrowing on
  // `if (!current) continue` holds for the rest of each iteration.
  let current: ParsedFileBlock | null = null
  let currentHunk: Hunk | null = null

  for (const line of lines) {
    if (line.startsWith('diff --git ')) {
      if (current) blocks.push(current)
      const headerMatch = DIFF_GIT_HEADER_RE.exec(line)
      current = {
        oldPath: null,
        newPath: null,
        headerOldPath: headerMatch?.[1] ?? null,
        headerNewPath: headerMatch?.[2] ?? null,
        isAdded: false,
        isDeleted: false,
        isRenamed: false,
        isBinary: false,
        hunks: []
      }
      currentHunk = null
      continue
    }
    if (!current) continue // preamble/trailing content outside any file block

    if (line.startsWith('new file mode')) {
      current.isAdded = true
      continue
    }
    if (line.startsWith('deleted file mode')) {
      current.isDeleted = true
      continue
    }
    if (line.startsWith('rename from ') || line.startsWith('rename to ')) {
      current.isRenamed = true
      continue
    }
    if (line.startsWith('Binary files ') && line.includes(' differ')) {
      current.isBinary = true
      continue
    }
    if (line.startsWith('--- ')) {
      const raw = line.slice(4).trim()
      current.oldPath = raw === '/dev/null' ? null : stripPrefix(raw)
      continue
    }
    if (line.startsWith('+++ ')) {
      const raw = line.slice(4).trim()
      current.newPath = raw === '/dev/null' ? null : stripPrefix(raw)
      continue
    }
    const hunkMatch = HUNK_HEADER_RE.exec(line)
    if (hunkMatch) {
      currentHunk = {
        oldStart: Number(hunkMatch[1]),
        oldLines: hunkMatch[2] !== undefined ? Number(hunkMatch[2]) : 1,
        newStart: Number(hunkMatch[3]),
        newLines: hunkMatch[4] !== undefined ? Number(hunkMatch[4]) : 1,
        lines: []
      }
      current.hunks.push(currentHunk)
      continue
    }
    if (currentHunk) {
      if (line.startsWith('\\')) continue // "\ No newline at end of file" -- ignore
      const marker = line.charAt(0)
      if (marker === '+' || marker === '-' || marker === ' ') {
        currentHunk.lines.push({ type: marker, text: line.slice(1) })
      } else if (line.length === 0) {
        // A stray blank context line that lost its leading space -- treat as
        // empty context rather than dropping it (defensive, never throw).
        currentHunk.lines.push({ type: ' ', text: '' })
      }
      // Anything else inside a hunk body (unrecognized marker) is ignored --
      // degrade, never throw.
    }
    // Header lines this parser doesn't need (`index <hash>..<hash> <mode>`,
    // `similarity index NN%`) fall through here and are ignored.
  }
  if (current) blocks.push(current)
  return blocks
}

function statusOf(block: ParsedFileBlock): DiffEntryStatus {
  if (block.isBinary) return 'binary'
  if (block.isAdded || block.oldPath === null) return 'added'
  if (block.isDeleted || block.newPath === null) return 'deleted'
  if (block.isRenamed) return 'renamed'
  return 'modified'
}

function displayPath(block: ParsedFileBlock): string {
  return block.newPath ?? block.headerNewPath ?? block.oldPath ?? block.headerOldPath ?? ''
}

// ---------------------------------------------------------------------
// Reconstruction (RD R4 step 4) -- pure-patch for add/delete (self-
// contained); git-plumbing primary for modified/renamed; hunk-replay onto
// whichever single side git resolved as the fallback; a graceful "could not
// reconstruct" per-file degradation as the last resort.
// ---------------------------------------------------------------------

function linesOf(text: string): string[] {
  return text.length > 0 ? text.split('\n') : []
}

function reconstructNewSideFromHunks(hunks: readonly Hunk[]): string {
  const out: string[] = []
  for (const hunk of hunks) for (const hunkLine of hunk.lines) if (hunkLine.type !== '-') out.push(hunkLine.text)
  return out.join('\n')
}

function reconstructOldSideFromHunks(hunks: readonly Hunk[]): string {
  const out: string[] = []
  for (const hunk of hunks) for (const hunkLine of hunk.lines) if (hunkLine.type !== '+') out.push(hunkLine.text)
  return out.join('\n')
}

/** Derives the "modified" full text from a KNOWN "original" full text + the file's hunks -- walks the original text's own line numbers (untouched, so no running offset is needed) copying unchanged spans verbatim and substituting each hunk's new-side content in place. */
function applyHunksForward(originalText: string, hunks: readonly Hunk[]): string {
  const originalLines = linesOf(originalText)
  const out: string[] = []
  let cursor = 0
  for (const hunk of hunks) {
    const start = Math.max(0, hunk.oldStart - 1)
    for (; cursor < start && cursor < originalLines.length; cursor++) out.push(originalLines[cursor])
    for (const hunkLine of hunk.lines) if (hunkLine.type !== '-') out.push(hunkLine.text)
    cursor = start + hunk.oldLines
  }
  for (; cursor < originalLines.length; cursor++) out.push(originalLines[cursor])
  return out.join('\n')
}

/** The mirror of `applyHunksForward` -- derives "original" from a KNOWN "modified" full text + hunks, walking the modified text's own line numbers. */
function applyHunksBackward(modifiedText: string, hunks: readonly Hunk[]): string {
  const modifiedLines = linesOf(modifiedText)
  const out: string[] = []
  let cursor = 0
  for (const hunk of hunks) {
    const start = Math.max(0, hunk.newStart - 1)
    for (; cursor < start && cursor < modifiedLines.length; cursor++) out.push(modifiedLines[cursor])
    for (const hunkLine of hunk.lines) if (hunkLine.type !== '+') out.push(hunkLine.text)
    cursor = start + hunk.newLines
  }
  for (; cursor < modifiedLines.length; cursor++) out.push(modifiedLines[cursor])
  return out.join('\n')
}

/** The graceful per-file "could not reconstruct -- showing patch" text (RD R4) -- the raw hunks, reassembled with their own `@@ ... @@` headers and `+`/`-`/` ` markers, read-only. */
function rawPatchText(block: ParsedFileBlock): string {
  const out: string[] = []
  for (const hunk of block.hunks) {
    out.push(`@@ -${hunk.oldStart},${hunk.oldLines} +${hunk.newStart},${hunk.newLines} @@`)
    for (const hunkLine of hunk.lines) out.push(`${hunkLine.type}${hunkLine.text}`)
  }
  return out.join('\n')
}

function truncateIfNeeded(text: string): { text: string; truncated: boolean } {
  if (Buffer.byteLength(text, 'utf-8') <= MAX_RECONSTRUCTED_BYTES) return { text, truncated: false }
  return { text: text.slice(0, MAX_RECONSTRUCTED_BYTES), truncated: true }
}

/**
 * `git -C <project> show <ref>:<path>` via a dedicated, bounded spawn (never
 * `spawnCfab` -- this is `git`, not the `cfab` binary). Read-only,
 * argv-array (`shell:false`). Resolves `null` (never rejects) on ANY
 * failure: spawn error, non-zero exit (unresolvable ref/path), or a timeout
 * past `GIT_SHOW_TIMEOUT_MS` -- the caller treats `null` as "this side
 * didn't resolve" and falls through to the next reconstruction tier.
 */
function gitShow(cwd: string, ref: string, relPath: string): Promise<string | null> {
  return new Promise((resolvePromise) => {
    let child: ReturnType<typeof spawn>
    try {
      child = spawn('git', ['show', `${ref}:${relPath}`], {
        cwd,
        shell: false,
        stdio: ['ignore', 'pipe', 'pipe']
      })
    } catch {
      resolvePromise(null)
      return
    }

    let stdout = ''
    let settled = false
    const finish = (result: string | null): void => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      resolvePromise(result)
    }
    const timer = setTimeout(() => {
      child.kill()
      finish(null)
    }, GIT_SHOW_TIMEOUT_MS)

    child.stdout?.on('data', (chunk: Buffer) => {
      stdout += chunk.toString('utf-8')
    })
    child.on('error', () => finish(null))
    child.on('close', (code) => finish(code === 0 ? stdout : null))
  })
}

interface ReconstructDeps {
  project?: string
  baseRef?: string
  headRef?: string
}

async function reconstructFile(
  block: ParsedFileBlock,
  deps: ReconstructDeps
): Promise<{ entry: DiffFileEntry; degraded: boolean }> {
  const path = displayPath(block)
  const status = statusOf(block)

  if (status === 'binary') {
    return { entry: { path, original: '', modified: '', status }, degraded: false }
  }

  if (status === 'added') {
    const { text, truncated } = truncateIfNeeded(reconstructNewSideFromHunks(block.hunks))
    return { entry: { path, original: '', modified: text, status, truncated: truncated || undefined }, degraded: false }
  }

  if (status === 'deleted') {
    const { text, truncated } = truncateIfNeeded(reconstructOldSideFromHunks(block.hunks))
    return { entry: { path, original: text, modified: '', status, truncated: truncated || undefined }, degraded: false }
  }

  // modified / renamed -- git-plumbing is the primary path in practice (3-
  // line context cannot yield full files).
  const { project, baseRef, headRef } = deps
  const oldGitPath = block.oldPath ?? block.headerOldPath ?? path
  const newGitPath = block.newPath ?? block.headerNewPath ?? path

  let original: string | null = null
  let modified: string | null = null
  if (project && baseRef && headRef) {
    ;[original, modified] = await Promise.all([
      gitShow(project, baseRef, oldGitPath),
      gitShow(project, headRef, newGitPath)
    ])
  }

  if (original !== null && modified !== null) {
    const o = truncateIfNeeded(original)
    const m = truncateIfNeeded(modified)
    return {
      entry: { path, original: o.text, modified: m.text, status, truncated: o.truncated || m.truncated || undefined },
      degraded: false
    }
  }
  if (original !== null && modified === null) {
    // Fallback-of-the-fallback: replay the hunks forward onto the resolved
    // original to derive the modified side.
    const o = truncateIfNeeded(original)
    const m = truncateIfNeeded(applyHunksForward(original, block.hunks))
    return {
      entry: { path, original: o.text, modified: m.text, status, truncated: o.truncated || m.truncated || undefined },
      degraded: false
    }
  }
  if (original === null && modified !== null) {
    const o = truncateIfNeeded(applyHunksBackward(modified, block.hunks))
    const m = truncateIfNeeded(modified)
    return {
      entry: { path, original: o.text, modified: m.text, status, truncated: o.truncated || m.truncated || undefined },
      degraded: false
    }
  }

  // No base resolved at all (git unavailable, refs/blob unresolvable, or the
  // header's Project/Range were absent/unusable) -- graceful per-file
  // degradation: show the raw patch text read-only rather than a hard error.
  return { entry: { path, original: '', modified: rawPatchText(block), status }, degraded: true }
}

// ---------------------------------------------------------------------
// Public entry points -- `diff.loadArtifact` (parse-only per-file SUMMARY
// list) and `diff.reconstructFile` (on-demand single-file reconstruction).
// Split so a 44-file artifact never reconstructs every file up front (never
// fires ~88 concurrent `git show` in one `Promise.all`) when the diff editor
// only ever displays ONE file at a time -- the plan's Performance note ("keep
// the step-4 loader per-file lazy where practical rather than eagerly
// reconstructing every file in a 44-file artifact up front") made load-
// bearing (RD R4).
// ---------------------------------------------------------------------

interface PreparedArtifact {
  blocks: ParsedFileBlock[]
  meta: DiffArtifactMeta
  deps: ReconstructDeps
  wrapperDegraded: boolean
}

/**
 * Shared read + markdown-unwrap + patch-parse for BOTH entry points. Reads
 * via the same scoped primitive `store.readArtifact` uses
 * (`isSafeRelativePath` + `readArtifact`) -- `diffArtifactPath` is
 * cfab-dir-relative, exactly like every other `store.*` path argument.
 * CHEAP by construction: it reads the artifact and parses the unified patch
 * into per-file blocks, but spawns NOTHING (`git show` happens only in
 * `reconstructFile`). Returns `null` for an out-of-scope path or a missing
 * artifact -- each caller degrades in its own shape. Never throws.
 *
 * `runRef` (the producer's own `run_id`, e.g. from `FactoryRunRef`) is used
 * ONLY as a fallback for `meta.run` when the artifact's own `Run:` line is
 * absent/malformed -- it is NOT used to resolve `project` by id. Mapping an
 * arbitrary `runRef` to a project id would need a lookup this loader has no
 * grounded source for (a run's `RunStateSnapshot` carries a `project_name`,
 * not a project id, and the two are not guaranteed to coincide) -- a
 * documented, deliberate scope limit, not a silently-dropped case: every
 * real corpus artifact carries its own absolute `Project:` header, which is
 * the resolution path this loader actually exercises.
 */
async function prepareArtifact(
  cfabDir: string,
  diffArtifactPath: string,
  runRef?: string
): Promise<PreparedArtifact | null> {
  if (!isSafeRelativePath(diffArtifactPath)) return null

  const absolutePath = join(cfabDir, diffArtifactPath)
  const raw = await readArtifact(absolutePath)
  if (!raw.exists) return null

  const header = parseHeader(raw.content)
  const { patch, degraded: wrapperDegraded } = extractPatchBody(raw.content)
  const blocks = parsePatch(patch)
  const { baseRef, headRef } = header.range ? splitRange(header.range) : {}
  const project = header.project && isAbsolute(header.project) ? header.project : undefined

  return {
    blocks,
    meta: { run: header.run || runRef || '', range: header.range, project: header.project },
    deps: { project, baseRef, headRef },
    wrapperDegraded
  }
}

/**
 * `diff.loadArtifact` -- loads + parses a factory `DIFF.md` artifact (RD R4)
 * and returns the per-file SUMMARY list (`path` + `status`) plus metadata,
 * NOT the reconstructed `(original, modified)` text (that is fetched lazily,
 * per selected file, via `reconstructDiffFile`). No `git show` runs here.
 * Never throws: an out-of-scope path, a missing artifact, or a malformed
 * wrapper degrades to `{ files: [], degraded: true }`. Top-level `degraded`
 * is the ARTIFACT-level signal (unreadable/unparseable wrapper); per-file
 * reconstruction degradation is reported by `reconstructDiffFile`.
 */
export async function loadDiffArtifact(
  cfabDir: string,
  diffArtifactPath: string,
  runRef?: string
): Promise<DiffLoadResult> {
  const prepared = await prepareArtifact(cfabDir, diffArtifactPath, runRef)
  if (!prepared) {
    return { files: [], meta: { run: runRef ?? '', range: '', project: '' }, degraded: true }
  }

  const files: DiffFileSummary[] = prepared.blocks.map((block) => ({
    path: displayPath(block),
    status: statusOf(block)
  }))

  return { files, meta: prepared.meta, degraded: prepared.wrapperDegraded || undefined }
}

/**
 * `diff.reconstructFile` -- reconstructs the `(original, modified)` pair for
 * ONE file (looked up by its `displayPath`) on demand (RD R4), the lazy
 * per-file counterpart to `loadDiffArtifact`'s summary list. Reconstructs
 * EXACTLY the requested file (at most two `git show` spawns for a modified
 * file), never the whole artifact -- so switching files costs one cheap
 * re-parse plus that file's own reconstruction, not another 88-spawn storm.
 * Never throws: an out-of-scope/missing artifact or an unknown `filePath`
 * resolves to `{ entry: null }`. Per-file `degraded` mirrors the old
 * top-level flag: set when this file fell through to the raw-patch fallback.
 */
export async function reconstructDiffFile(
  cfabDir: string,
  diffArtifactPath: string,
  filePath: string,
  runRef?: string
): Promise<DiffFileReconstruction> {
  const prepared = await prepareArtifact(cfabDir, diffArtifactPath, runRef)
  if (!prepared) return { entry: null, degraded: true }

  const block = prepared.blocks.find((candidate) => displayPath(candidate) === filePath)
  if (!block) return { entry: null, degraded: false }

  const { entry, degraded } = await reconstructFile(block, prepared.deps)
  return { entry, degraded }
}
