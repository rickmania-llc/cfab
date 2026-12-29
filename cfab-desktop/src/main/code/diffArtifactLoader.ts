// Turns a factory run's `DIFF.md` (a unified patch inside markdown) into the two full texts per file that the
// diff editor needs. The patch has only 3 lines of context, so for changed files the texts come from `git show`
// in the run's project, with hunk replay and then the raw patch as fallbacks.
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

/** So that a hung `git` cannot stall the whole load. */
const GIT_SHOW_TIMEOUT_MS = 5000

/** A coarse cap, so that a pathological blob does not bloat the IPC message. */
const MAX_RECONSTRUCTED_BYTES = 5 * 1024 * 1024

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

/** The fenced `diff` block; without one, everything from the first `diff --git` on, marked degraded. */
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
  /** From the `--- a/<path>` line; `null` for `/dev/null` or no such line. */
  oldPath: string | null
  /** From the `+++ b/<path>` line; `null` for `/dev/null` or no such line. */
  newPath: string | null
  /** Paths from the `diff --git` line. An empty added or deleted file has no `---`, `+++` or hunk, only these. */
  headerOldPath: string | null
  headerNewPath: string | null
  isAdded: boolean
  isDeleted: boolean
  isRenamed: boolean
  isBinary: boolean
  hunks: Hunk[]
}

/** Assumes git's default `a/` and `b/` prefixes. */
function stripPrefix(rawPath: string): string {
  if (rawPath.startsWith('a/') || rawPath.startsWith('b/')) return rawPath.slice(2)
  return rawPath
}

const HUNK_HEADER_RE = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/
/** Splits at the first ` b/`, so a path that contains ` b/` is split wrongly. */
const DIFF_GIT_HEADER_RE = /^diff --git a\/(.+?) b\/(.+)$/

function parsePatch(patch: string): ParsedFileBlock[] {
  const lines = patch.replace(/\r\n/g, '\n').split('\n')
  const blocks: ParsedFileBlock[] = []
  // Assigned in the loop, not in a closure, so TypeScript narrows it after `if (!current) continue`.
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
        // A blank context line that lost its leading space.
        currentHunk.lines.push({ type: ' ', text: '' })
      }
    }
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

/** The new text from the full old text and the hunks. Old line numbers need no offset: the source is not changed. */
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

/** The reverse of `applyHunksForward`: the old text from the new one. */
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

/** Shown when neither side resolves: the hunks as patch text. */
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

/** `git show <ref>:<path>`; resolves `null` on any failure, so the caller tries the next way of rebuilding. */
function gitShow(cwd: string, ref: string, relPath: string): Promise<string | null> {
  // The ref comes from the file: git would take one with a dash as an option, and `--output=` writes a file.
  if (ref.startsWith('-')) return Promise.resolve(null)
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

  // Changed and renamed files need git: the patch does not hold the whole file.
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

  return { entry: { path, original: '', modified: rawPatchText(block), status }, degraded: true }
}

// Listing and rebuilding are separate, so that a large diff runs `git show` for the selected file only.

interface PreparedArtifact {
  blocks: ParsedFileBlock[]
  meta: DiffArtifactMeta
  deps: ReconstructDeps
  wrapperDegraded: boolean
}

/**
 * Reads and parses the artifact for both entry points, without running git; `null` if out of scope or missing.
 * `runRef` only fills a missing `Run:` line: the project comes from the `Project:` header alone.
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

/** The changed files without their texts. Never throws: a missing artifact gives an empty, degraded result. */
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
 * Rebuilds one file, found by its path; never throws, and a missing artifact or unknown path gives `entry: null`.
 * `degraded` is set when the artifact cannot be read or only the raw patch can be shown.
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
