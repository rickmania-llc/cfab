// Read-only `listDir` and `readFile` inside a project's source root. `store/readScope.ts` only guards paths under
// the store, so this checks each path against the root given in the call.
import { readdir, readFile as fsReadFile } from 'node:fs/promises'
import { isAbsolute, join, normalize, relative } from 'node:path'
import type { SourceEntry, SourceFileReadResult } from '../../shared/types/code'

/** Never listed in the file tree. `sourceWatcher.ts` ignores the same names; keep the two in step. */
const IGNORED_ENTRY_NAMES = new Set(['node_modules', '.git'])

/** Whether `child` is `parent` or inside it, by `path.relative`, not by string prefix. */
function isPathWithin(parent: string, child: string): boolean {
  const rel = relative(parent, child)
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel))
}

/**
 * `relPath` joined to `root`, or `null` if it would leave `root` or `root` is not absolute.
 * The check is on the path text only: symlinks are not resolved.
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
  /** The store folder: a source root may not be it, contain it or be inside it. */
  getCfabDir: () => Promise<string>
}

/** Reads only inside the `root` of each call; it does not check that the root belongs to a known project. */
export class SourceRootReader {
  private readonly deps: SourceRootReaderDeps

  constructor(deps: SourceRootReaderDeps) {
    this.deps = deps
  }

  /** Never throws: out of scope, missing and unreadable all give `exists: false`. */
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

  /** One level only, as the tree loads a folder when it is opened. Directories first; `null` if it cannot be listed. */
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

  private async resolveScoped(root: string, relPath: string): Promise<string | null> {
    if (!(await this.isAllowedRoot(root))) return null
    return resolveWithinRoot(root, relPath)
  }

  /** `root` comes from the renderer, so it is not trusted: it must be absolute and must not overlap the store. */
  private async isAllowedRoot(root: string): Promise<boolean> {
    if (!root || !isAbsolute(root)) return false
    const cfabDir = await this.deps.getCfabDir()
    return !isPathWithin(cfabDir, root) && !isPathWithin(root, cfabDir)
  }
}
