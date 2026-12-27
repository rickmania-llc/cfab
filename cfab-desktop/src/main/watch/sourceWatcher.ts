// On-demand watches for open source roots and files, kept apart from the store watch so that a large repository
// cannot degrade it. `subscriptions.ts` starts each on the first subscriber and closes it after the last.

import chokidar, { type FSWatcher } from 'chokidar'
import { isAbsolute } from 'node:path'
import { stat } from 'node:fs/promises'
import { isAllowedProjectRoot, isPathWithin, ProjectRootCache } from './projectRootAllowlist'

const IGNORED_DIR_NAMES = ['node_modules', '.git']

/** The root and its immediate children only: the navigator re-lists on any change, and source trees can be huge. */
const SHALLOW_DEPTH = 1

export interface SourceWatcherDeps {
  /** Fires once per file event; the caller coalesces. */
  onChange: (projectId: string) => void
  getCfabDir: () => Promise<string>
  /** The project roots the CLI knows; a root must be one of them or lie inside one. */
  getProjectRoots: () => Promise<string[]>
}

export class SourceWatcherManager {
  private readonly deps: SourceWatcherDeps
  private readonly watchers = new Map<string, FSWatcher>()
  private readonly projectRoots: ProjectRootCache

  constructor(deps: SourceWatcherDeps) {
    this.deps = deps
    this.projectRoots = new ProjectRootCache(deps.getProjectRoots)
  }

  async register(projectId: string, root: string): Promise<void> {
    if (this.watchers.has(projectId)) return
    if (!(await this.isAllowedRoot(root))) return

    const watcher = chokidar.watch(root, {
      depth: SHALLOW_DEPTH,
      followSymlinks: false,
      ignoreInitial: true,
      ignored: (candidatePath: string) => {
        const segments = candidatePath.split(/[\\/]/)
        return IGNORED_DIR_NAMES.some((ignored) => segments.includes(ignored))
      }
    })

    const emitChange = (): void => this.deps.onChange(projectId)
    watcher.on('add', emitChange)
    watcher.on('change', emitChange)
    watcher.on('unlink', emitChange)
    watcher.on('addDir', emitChange)
    watcher.on('unlinkDir', emitChange)
    // A failing watch only stops one panel's live updates, so it must not crash the main process.
    watcher.on('error', () => this.watchers.delete(projectId))

    this.watchers.set(projectId, watcher)
  }

  async teardown(projectId: string): Promise<void> {
    const watcher = this.watchers.get(projectId)
    if (!watcher) return
    this.watchers.delete(projectId)
    await watcher.close()
  }

  async stopAll(): Promise<void> {
    await Promise.all([...this.watchers.keys()].map((projectId) => this.teardown(projectId)))
  }

  isRegistered(projectId: string): boolean {
    return this.watchers.has(projectId)
  }

  // `root` arrives from the renderer, so it must pass the same project-root allowlist the git service uses.
  private isAllowedRoot(root: string): Promise<boolean> {
    return isAllowedProjectRoot(root, { getCfabDir: this.deps.getCfabDir, projectRoots: this.projectRoots })
  }
}

export interface OpenFileWatcherDeps {
  /** Fires once per file event; the caller coalesces. */
  onChange: (absolutePath: string) => void
  /** Files inside the store are refused: the store watch covers them. */
  getCfabDir: () => Promise<string>
  /** The project roots the CLI knows; the file must lie inside one. */
  getProjectRoots: () => Promise<string[]>
}

/**
 * Watches single open source files (`file:{absolutePath}` topics). The shallow root watch neither sees a change
 * deep in the tree nor publishes a per-file topic.
 */
export class OpenFileWatcherManager {
  private readonly deps: OpenFileWatcherDeps
  private readonly watchers = new Map<string, FSWatcher>()
  private readonly projectRoots: ProjectRootCache

  constructor(deps: OpenFileWatcherDeps) {
    this.deps = deps
    this.projectRoots = new ProjectRootCache(deps.getProjectRoots)
  }

  async register(absolutePath: string): Promise<void> {
    if (this.watchers.has(absolutePath)) return
    if (!(await this.isAllowedFile(absolutePath))) return

    const watcher = chokidar.watch(absolutePath, {
      depth: 0,
      followSymlinks: false,
      ignoreInitial: true,
      // A save can land as truncate then write; waiting for it to settle avoids reporting a half-written file.
      awaitWriteFinish: { stabilityThreshold: 120, pollInterval: 40 }
    })

    const emitChange = (): void => this.deps.onChange(absolutePath)
    watcher.on('add', emitChange)
    watcher.on('change', emitChange)
    watcher.on('unlink', emitChange)
    // As for source roots: a failing watch must not crash the main process.
    watcher.on('error', () => this.watchers.delete(absolutePath))

    this.watchers.set(absolutePath, watcher)
  }

  async teardown(absolutePath: string): Promise<void> {
    const watcher = this.watchers.get(absolutePath)
    if (!watcher) return
    this.watchers.delete(absolutePath)
    await watcher.close()
  }

  async stopAll(): Promise<void> {
    await Promise.all([...this.watchers.keys()].map((path) => this.teardown(path)))
  }

  isRegistered(absolutePath: string): boolean {
    return this.watchers.has(absolutePath)
  }

  /** The path comes from the renderer. This only limits what is watched; reads are guarded by the source reader. */
  private async isAllowedFile(absolutePath: string): Promise<boolean> {
    if (!absolutePath || !isAbsolute(absolutePath)) return false

    const cfabDir = await this.deps.getCfabDir()
    if (isPathWithin(cfabDir, absolutePath)) return false

    if (!(await this.projectRoots.isWithinAllowedRoot(absolutePath))) return false

    try {
      const stats = await stat(absolutePath)
      return stats.isFile()
    } catch {
      return false
    }
  }
}
