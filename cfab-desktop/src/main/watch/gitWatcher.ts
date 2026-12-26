// On-demand watch of a project's git metadata for the `git:{projectId}` topic: HEAD moves, index updates and
// local branch refs. Ref-counted like the source watch, and separate from it, because that one ignores `.git`.
import chokidar, { type FSWatcher } from 'chokidar'
import { isWatchedGitPath } from '../git/gitParse'

export interface GitWatchDirs {
  gitDir: string
  commonDir: string
}

export interface GitWatcherDeps {
  onChange: (projectId: string) => void
  /** `null` when the root is not an allowed repository, which leaves nothing to watch. */
  resolveDirs: (root: string) => Promise<GitWatchDirs | null>
}

export class GitWatcherManager {
  private readonly deps: GitWatcherDeps
  private readonly watchers = new Map<string, FSWatcher>()
  /** Roots still wanted; a teardown that lands while dirs are being resolved cancels the pending registration. */
  private readonly wanted = new Map<string, string>()

  constructor(deps: GitWatcherDeps) {
    this.deps = deps
  }

  async register(projectId: string, root: string): Promise<void> {
    if (this.watchers.has(projectId)) return
    this.wanted.set(projectId, root)
    const dirs = await this.deps.resolveDirs(root)
    if (!dirs || this.wanted.get(projectId) !== root || this.watchers.has(projectId)) return

    const watchPaths = dirs.gitDir === dirs.commonDir ? [dirs.gitDir] : [dirs.gitDir, dirs.commonDir]
    const watcher = chokidar.watch(watchPaths, {
      followSymlinks: false,
      ignoreInitial: true,
      ignored: (candidate: string) => !isWatchedGitPath(candidate, dirs)
    })
    const emitChange = (): void => this.deps.onChange(projectId)
    watcher.on('add', emitChange)
    watcher.on('change', emitChange)
    watcher.on('unlink', emitChange)
    watcher.on('unlinkDir', emitChange)
    // A broken metadata watch only costs live updates; the next subscriber retries.
    watcher.on('error', () => this.watchers.delete(projectId))
    this.watchers.set(projectId, watcher)
  }

  async teardown(projectId: string): Promise<void> {
    this.wanted.delete(projectId)
    const watcher = this.watchers.get(projectId)
    if (!watcher) return
    this.watchers.delete(projectId)
    await watcher.close()
  }

  async stopAll(): Promise<void> {
    await Promise.all([...this.watchers.keys()].map((projectId) => this.teardown(projectId)))
  }
}
