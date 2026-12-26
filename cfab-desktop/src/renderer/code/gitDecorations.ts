// Turns a git change list into what the file tree draws: a status per file, a roll-up per folder, rows for
// deleted files that no listing contains any more, and the synthetic tree "Changed only" renders.
import type { SourceEntry } from '../../shared/types/code'
import type { GitChangeCode, GitFileChange } from '../../shared/types/git'

/** A folder takes the most urgent status among its descendants. */
const SEVERITY: Record<GitChangeCode, number> = { C: 6, D: 5, A: 4, R: 3, M: 2, U: 1 }

export const CHANGE_LABELS: Record<GitChangeCode, string> = {
  M: 'Modified',
  A: 'Added',
  D: 'Deleted',
  R: 'Renamed',
  U: 'Untracked',
  C: 'Conflicted'
}

export interface ChangeIndex {
  byPath: ReadonlyMap<string, GitFileChange>
  folders: ReadonlyMap<string, { code: GitChangeCode; count: number }>
  /** Deleted files, and the folders above them, keyed by parent folder ('' for the root). */
  ghosts: ReadonlyMap<string, SourceEntry[]>
  /** Folders above a deleted file; one that no longer exists on disk lists as empty rather than failing. */
  ghostDirs: ReadonlySet<string>
  untrackedDirs: ReadonlySet<string>
  size: number
}

export interface Decoration {
  code: GitChangeCode
  /** Folders only: how many changed files sit under it. */
  count?: number
  oldPath?: string
}

function parentOf(path: string): string {
  const slash = path.lastIndexOf('/')
  return slash === -1 ? '' : path.slice(0, slash)
}

function ancestorsOf(path: string): string[] {
  const ancestors: string[] = []
  for (let parent = parentOf(path); parent !== ''; parent = parentOf(parent)) ancestors.push(parent)
  return ancestors
}

function baseNameOf(path: string): string {
  return path.slice(path.lastIndexOf('/') + 1)
}

export function sortEntries(entries: SourceEntry[]): SourceEntry[] {
  return entries.sort((a, b) => {
    if (a.isDirectory !== b.isDirectory) return a.isDirectory ? -1 : 1
    return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
  })
}

export function buildChangeIndex(changes: readonly GitFileChange[]): ChangeIndex {
  const byPath = new Map<string, GitFileChange>()
  const folders = new Map<string, { code: GitChangeCode; count: number }>()
  const ghosts = new Map<string, Map<string, SourceEntry>>()
  const ghostDirs = new Set<string>()
  const untrackedDirs = new Set<string>()
  const addGhost = (entry: SourceEntry): void => {
    const parent = parentOf(entry.path)
    const siblings = ghosts.get(parent) ?? new Map<string, SourceEntry>()
    siblings.set(entry.path, entry)
    ghosts.set(parent, siblings)
  }

  for (const change of changes) {
    byPath.set(change.path, change)
    if (change.isDir) untrackedDirs.add(change.path)
    if (change.code === 'D') {
      addGhost({ name: baseNameOf(change.path), path: change.path, isDirectory: false })
      for (const ancestor of ancestorsOf(change.path)) {
        ghostDirs.add(ancestor)
        addGhost({ name: baseNameOf(ancestor), path: ancestor, isDirectory: true })
      }
    }
    for (const ancestor of ancestorsOf(change.path)) {
      const current = folders.get(ancestor)
      const code = !current || SEVERITY[change.code] > SEVERITY[current.code] ? change.code : current.code
      folders.set(ancestor, { code, count: (current?.count ?? 0) + 1 })
    }
  }
  const ghostLists = new Map<string, SourceEntry[]>()
  for (const [parent, entries] of ghosts) ghostLists.set(parent, [...entries.values()])
  return { byPath, folders, ghosts: ghostLists, ghostDirs, untrackedDirs, size: changes.length }
}

export function decorationFor(index: ChangeIndex, path: string, isDirectory: boolean): Decoration | null {
  const direct = index.byPath.get(path)
  if (direct) return direct.isDir ? { code: 'U' } : { code: direct.code, ...(direct.oldPath ? { oldPath: direct.oldPath } : {}) }
  if (isDirectory) {
    const folder = index.folders.get(path)
    if (folder) return { code: folder.code, count: folder.count }
  }
  for (const ancestor of ancestorsOf(path)) if (index.untrackedDirs.has(ancestor)) return { code: 'U' }
  return null
}

// A deleted file (and a folder emptied by deletions) is gone from the listing, so it is added back to be drawn struck through.
export function withGhosts(entries: readonly SourceEntry[], dirPath: string, index: ChangeIndex | undefined): SourceEntry[] {
  const ghosts = index?.ghosts.get(dirPath)
  if (!ghosts) return [...entries]
  const present = new Set(entries.map((entry) => entry.path))
  return sortEntries([...entries, ...ghosts.filter((ghost) => !present.has(ghost.path))])
}

// Every changed file under its folders, all of which start expanded; untracked folders stay lazy and list on demand.
export function changedTreeNodes(changes: readonly GitFileChange[], filter: string): Map<string, SourceEntry[]> {
  const needle = filter.toLowerCase()
  const nodes = new Map<string, Map<string, SourceEntry>>()
  const add = (dir: string, entry: SourceEntry): void => {
    const siblings = nodes.get(dir) ?? new Map<string, SourceEntry>()
    siblings.set(entry.path, entry)
    nodes.set(dir, siblings)
  }
  for (const change of changes) {
    if (needle && !change.path.toLowerCase().includes(needle)) continue
    add(parentOf(change.path), { name: baseNameOf(change.path), path: change.path, isDirectory: Boolean(change.isDir) })
    for (const ancestor of ancestorsOf(change.path)) {
      add(parentOf(ancestor), { name: baseNameOf(ancestor), path: ancestor, isDirectory: true })
    }
  }
  const sorted = new Map<string, SourceEntry[]>()
  for (const [dir, entries] of nodes) sorted.set(dir, sortEntries([...entries.values()]))
  return sorted
}

/** Collapses a chain of single-folder children into one row, as VS Code's compact folders do. */
export function compactChain(entry: SourceEntry, nodes: ReadonlyMap<string, SourceEntry[]>): { label: string; tail: SourceEntry } {
  let label = entry.name
  let tail = entry
  for (;;) {
    const children = nodes.get(tail.path)
    if (!children || children.length !== 1 || !children[0].isDirectory || !nodes.has(children[0].path)) break
    tail = children[0]
    label = `${label}/${tail.name}`
  }
  return { label, tail }
}
