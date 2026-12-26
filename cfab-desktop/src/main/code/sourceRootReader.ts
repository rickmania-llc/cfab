// The thin main-process source-root read surface (RD d13-code-panels R1
// seam, R2's own step). `listDir`/`readFile`, scoped STRICTLY to CLI-resolved
// roots -- D:3 owns the read-SCOPE policy ("CLI-resolved project source
// roots are readable read-only for the code domain", D:3 RD Requirement 2);
// this module owns the thin fs MECHANISM the FileTree (R1) and code-viewer
// (R2) call. See the RD's R1 "Seam decision" for the full split-of-
// responsibility rationale; if D:3 ever exports this surface directly on the
// StoreReader, this module collapses to a thin re-export -- the renderer call
// sites and the containment guard below are unchanged either way.
//
// Built incrementally, matching the plan's own R1/R2 split of this single
// file across two steps: R2 landed `readFile` (file CONTENT, needed
// immediately to prove the Monaco construction + live-reload pattern); this
// commit (R1) adds `listDir`, now that the RootPicker/FileTree UI exists to
// actually drive which directory gets listed. Both methods share the exact
// same containment guard from the start -- there is no safe interim version
// of a renderer-facing fs read with a looser guard.
//
// -- Why this needs its OWN containment guard, not `readScope.ts`'s --
// `src/main/store/readScope.ts`'s `isSafeRelativePath` guards paths relative
// to the cfab-dir STORE root only (`join(cfabDir, relPath)`). A source
// root is an arbitrary absolute path elsewhere on disk (a knowledge-layer
// project's own checkout) -- there is no single fixed root to join against,
// so this module takes `root` as an explicit argument on every call and
// verifies containment against THAT root, per call, rather than a
// module-level constant.
import { readdir, readFile as fsReadFile } from 'node:fs/promises'
import { isAbsolute, join, normalize, relative } from 'node:path'
import type { SourceEntry, SourceFileReadResult } from '../../shared/types/code'

/** Basenames the FileTree never lists (RD R1: churn under these is not "structure" the navigator should ever surface) -- mirrors `sourceWatcher.ts`'s own `IGNORED_DIR_NAMES` (kept in sync by hand, same duplication precedent as this file's `isPathWithin`). */
const IGNORED_ENTRY_NAMES = new Set(['node_modules', '.git'])

/**
 * Whether `child` is `parent` itself or nested inside it, computed via
 * `path.relative` so it holds across platforms/separators -- the same
 * containment test `src/main/watch/sourceWatcher.ts`'s `isAllowedRoot`
 * already uses for the SAME class of "is this really under the resolved
 * root, not merely path-string-prefixed" question. Duplicated here (a small,
 * pure, single-purpose helper) rather than importing across modules that
 * otherwise have no reason to depend on each other -- mirrors this
 * codebase's own precedent (`topicMap.ts`'s `NEVER_CLASSIFY_BASENAMES`
 * duplicating `readScope.ts`'s `FORBIDDEN_BASENAMES` with the same
 * "kept in sync by hand" note).
 */
function isPathWithin(parent: string, child: string): boolean {
  const rel = relative(parent, child)
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel))
}

/**
 * Resolves `relPath` against `root`, rejecting anything that would escape
 * `root` via `..` traversal (RD R1/R2: "normalization that rejects traversal
 * outside the resolved root"). `root` itself must already be an absolute
 * path -- callers pass whatever `store.resolveSourceRoot` returned; a
 * relative/empty `root` is refused outright (it did not come from a real CLI
 * resolution). Returns `null` for anything unsafe -- never throws.
 */
export function resolveWithinRoot(root: string, relPath: string): string | null {
  if (!root || !isAbsolute(root)) return null
  const normalizedRel = normalize(relPath && relPath.length > 0 ? relPath : '.')
  if (isAbsolute(normalizedRel)) return null
  const resolved = join(root, normalizedRel)
  if (!isPathWithin(root, resolved)) return null
  return resolved
}

export interface SourceRootReaderDeps {
  /**
   * Resolves the current cfab-dir (mirrors `StoreReader`/`WatcherService`'s
   * own live-settings convention) -- a source root must never be the store
   * itself or contain/be contained by it (the same baseline safety property
   * `sourceWatcher.ts`'s `isAllowedRoot` enforces for the watch side of this
   * same seam).
   */
  getCfabDir: () => Promise<string>
}

/**
 * The R1-seam service (RD R1/R2). Every method is read-only, scoped to
 * whatever `root` the caller supplies -- this class never itself decides
 * what counts as a legitimate project source root (that is `store.
 * resolveSourceRoot`'s job, via the C5 CLI joiner); it only ever refuses to
 * read outside `root`, and refuses `root` itself when it collides with the
 * cfab-dir store.
 */
export class SourceRootReader {
  private readonly deps: SourceRootReaderDeps

  constructor(deps: SourceRootReaderDeps) {
    this.deps = deps
  }

  /**
   * `source.readFile(root, relPath) -> {content, exists}` (RD R1/R2 API
   * Surface table). Never throws: an out-of-scope `root`/`relPath`, a
   * missing file, or an unreadable path all degrade to `exists:false` --
   * exactly the same "typed empty, never throw" discipline
   * `store.readArtifact` already established for the cfab-dir store side.
   */
  async readFile(root: string, relPath: string): Promise<SourceFileReadResult> {
    const resolved = await this.resolveScoped(root, relPath)
    if (!resolved) return { content: '', exists: false }
    try {
      const content = await fsReadFile(resolved, 'utf-8')
      return { content, exists: true }
    } catch {
      return { content: '', exists: false }
    }
  }

  /**
   * `source.listDir(root, relPath) -> entries[]` (RD R1 API Surface table).
   * Directory listing, one level deep (the FileTree lists lazily, one
   * expand at a time -- never an eager whole-tree walk of a potentially huge
   * source repo). Returns `null` for an out-of-scope root/path, a missing
   * directory, or a path that resolves to a file rather than a directory --
   * never throws. Entries are sorted directories-first, then
   * case-insensitively by name (a stable, conventional file-tree order);
   * `node_modules`/`.git` are never listed, mirroring the shallow watch's own
   * `sourceWatcher.ts` ignore set.
   */
  async listDir(root: string, relPath: string): Promise<SourceEntry[] | null> {
    const resolved = await this.resolveScoped(root, relPath)
    if (!resolved) return null
    try {
      const dirents = await readdir(resolved, { withFileTypes: true })
      const entries: SourceEntry[] = dirents
        .filter((dirent) => (dirent.isDirectory() || dirent.isFile()) && !IGNORED_ENTRY_NAMES.has(dirent.name))
        .map((dirent) => ({
          name: dirent.name,
          path: relPath && relPath !== '.' ? `${relPath}/${dirent.name}` : dirent.name,
          isDirectory: dirent.isDirectory()
        }))
      entries.sort((a, b) => {
        if (a.isDirectory !== b.isDirectory) return a.isDirectory ? -1 : 1
        return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
      })
      return entries
    } catch {
      return null
    }
  }

  /** Shared root-scope + within-root resolution for every method on this class. */
  private async resolveScoped(root: string, relPath: string): Promise<string | null> {
    if (!(await this.isAllowedRoot(root))) return null
    return resolveWithinRoot(root, relPath)
  }

  /**
   * Interim resolved-root validation (mirrors `sourceWatcher.ts`'s own
   * `isAllowedRoot` doc comment verbatim: D:3 does not expose a single named
   * allow-list artifact this feature can import directly -- `resolveSourceRoot`
   * trusts whatever the CLI resolves for a given project, and the CLI is the
   * source of truth for what a legitimate project source root is). Enforces
   * the baseline safety property that actually matters here: `root` must be
   * an absolute path that is neither the cfab-dir store itself nor an
   * ancestor/descendant of it. `root` arrives over IPC from the renderer
   * (untrusted input) and must never be trusted blindly.
   */
  private async isAllowedRoot(root: string): Promise<boolean> {
    if (!root || !isAbsolute(root)) return false
    const cfabDir = await this.deps.getCfabDir()
    return !isPathWithin(cfabDir, root) && !isPathWithin(root, cfabDir)
  }
}
