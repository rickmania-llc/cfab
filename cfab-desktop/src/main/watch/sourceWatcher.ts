// The on-demand shallow source-root watch manager for the `source:{projectId}`
// topic (RD d4-watcher-topics R1/R4; added 2026-07-06, origin: D:13
// code-panels coordination). A **separate** chokidar instance per resolved
// root -- kept off the always-on store watch tree (`WatcherService.ts`) so a
// large source repo can never degrade it -- shallow/dir-level, with
// `node_modules`/`.git` ignored by default, ref-counted registration/
// teardown driven entirely by `subscriptions.ts` (first-attach / last-detach).

import chokidar, { type FSWatcher } from 'chokidar'
import { isAbsolute } from 'node:path'
import { stat } from 'node:fs/promises'
import { isAllowedProjectRoot, isPathWithin, ProjectRootCache } from './projectRootAllowlist'

/** Conservative default ignores (RD R1) -- churn under these is not "structure changed" for the code-navigator. */
const IGNORED_DIR_NAMES = ['node_modules', '.git']

/**
 * Shallow depth: the navigator only needs "something changed under the
 * root" at a dir-level -- it re-lists, it never replays (RD R1). `depth: 1`
 * watches the root and its immediate children's contents without
 * recursing arbitrarily deep into a potentially huge source tree.
 */
const SHALLOW_DEPTH = 1

export interface SourceWatcherDeps {
  /** Fires (once per underlying fs event; coalescing happens upstream, in the caller) whenever something changes under `projectId`'s registered root. */
  onChange: (projectId: string) => void
  /** Resolves the current cfab-dir -- a source root must never be the store itself or contain/be contained by it. */
  getCfabDir: () => Promise<string>
  /**
   * R-H1 (d16-desktop-punch-list): resolves the CLI-authoritative set of
   * legitimate project source roots (`CliInvoker.listProjects`, main/
   * index.ts) -- `isAllowedRoot` now accepts a `root` only if it is (or is
   * within) one of these, replacing the pre-R-H1 "any existing absolute
   * directory outside the store" interim guard.
   */
  getProjectRoots: () => Promise<string[]>
}

/**
 * Manages the on-demand shallow chokidar instances for `source:{projectId}`
 * subscriptions. One instance per currently-open project source root;
 * nothing is watched until the first subscriber attaches (`register`), and
 * an instance is closed the moment its last subscriber detaches
 * (`teardown`) -- source trees can be huge, so this must never be always-on.
 */
export class SourceWatcherManager {
  private readonly deps: SourceWatcherDeps
  private readonly watchers = new Map<string, FSWatcher>()
  private readonly projectRoots: ProjectRootCache

  constructor(deps: SourceWatcherDeps) {
    this.deps = deps
    this.projectRoots = new ProjectRootCache(deps.getProjectRoots)
  }

  /**
   * Registers the dedicated instance for `projectId` at `root` -- called on
   * the first subscriber (ref-counted by `subscriptions.ts`). No-op if
   * already registered or if `root` fails validation (a renderer cannot ask
   * this service to watch an arbitrary fs path).
   */
  async register(projectId: string, root: string): Promise<void> {
    if (this.watchers.has(projectId)) return
    if (!(await this.isAllowedRoot(root))) return

    const watcher = chokidar.watch(root, {
      depth: SHALLOW_DEPTH,
      // Never symlink traversal here either -- this is a structural
      // "something changed" signal, not a content read; consistency with
      // the RD's blanket branch-detection discipline is deliberate even
      // though this instance has nothing to do with branch switching.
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
    // A source-root instance failing is a degraded corner of one panel's
    // structure watch, never a reason to crash main (RD R8's discipline
    // applies here too) -- swallow and let the next register() attempt
    // (e.g. the navigator resubscribing) try again.
    watcher.on('error', () => this.watchers.delete(projectId))

    this.watchers.set(projectId, watcher)
  }

  /** Tears the dedicated instance for `projectId` down -- called on the last unsubscribe (ref-counted by `subscriptions.ts`). No leak: the underlying chokidar instance is closed, not just dereferenced. */
  async teardown(projectId: string): Promise<void> {
    const watcher = this.watchers.get(projectId)
    if (!watcher) return
    this.watchers.delete(projectId)
    await watcher.close()
  }

  /** Closes every open instance (app shutdown). */
  async stopAll(): Promise<void> {
    await Promise.all([...this.watchers.keys()].map((projectId) => this.teardown(projectId)))
  }

  /** Whether `projectId` currently has a registered instance (test/inspection seam). */
  isRegistered(projectId: string): boolean {
    return this.watchers.has(projectId)
  }

  // `root` arrives from the renderer, so it must pass the same project-root allowlist the git service uses.
  private isAllowedRoot(root: string): Promise<boolean> {
    return isAllowedProjectRoot(root, { getCfabDir: this.deps.getCfabDir, projectRoots: this.projectRoots })
  }
}

export interface OpenFileWatcherDeps {
  /** Fires (once per underlying fs event; coalescing happens upstream, in the caller) whenever the watched file at `absolutePath` changes on disk. */
  onChange: (absolutePath: string) => void
  /** Resolves the current cfab-dir -- a watched source file must never live inside the store itself (that subtree is the always-on `WatcherService` tree's job). */
  getCfabDir: () => Promise<string>
  /** R-H1 (d16-desktop-punch-list): same CLI-resolved project-root source `SourceWatcherDeps.getProjectRoots` uses -- `isAllowedFile` accepts `absolutePath` only when it falls within one of these roots. */
  getProjectRoots: () => Promise<string[]>
}

/**
 * Manages targeted single-file chokidar instances for `file:{absolutePath}`
 * subscriptions whose path is an absolute SOURCE-file path (RD d13-code-panels
 * R2, "view-state-preserving live reload"). The shallow `source:{projectId}`
 * root watch above is a dir-level "structure changed" signal for the
 * navigator; it deliberately does NOT recurse deep enough to see a nested open
 * file's *content* change, and it emits `source:{projectId}`, never the
 * per-file `file:{absolutePath}` topic the code-viewer's `useCodeFile`
 * subscribes to. This manager is that previously-absent publisher: the
 * cheapest possible watch -- ONE file, at any depth -- registered on the first
 * subscriber to that file's topic and torn down on the last, ref-counted by
 * `subscriptions.ts` exactly like the source-root instances. Store-file `file:`
 * topics (planning/factory, whose paths are cfab-dir-relative, not absolute)
 * are unaffected -- they never reach this manager.
 */
export class OpenFileWatcherManager {
  private readonly deps: OpenFileWatcherDeps
  private readonly watchers = new Map<string, FSWatcher>()
  private readonly projectRoots: ProjectRootCache

  constructor(deps: OpenFileWatcherDeps) {
    this.deps = deps
    this.projectRoots = new ProjectRootCache(deps.getProjectRoots)
  }

  /** Registers the dedicated instance for `absolutePath` -- called on the first subscriber (ref-counted by `subscriptions.ts`). No-op if already registered or if the path fails validation. */
  async register(absolutePath: string): Promise<void> {
    if (this.watchers.has(absolutePath)) return
    if (!(await this.isAllowedFile(absolutePath))) return

    const watcher = chokidar.watch(absolutePath, {
      depth: 0,
      followSymlinks: false,
      ignoreInitial: true,
      // An editor save-in-place can land as a rapid truncate+write; let
      // chokidar settle so we emit one "changed" per real save, never a
      // half-written intermediate. Cheap for a single file.
      awaitWriteFinish: { stabilityThreshold: 120, pollInterval: 40 }
    })

    const emitChange = (): void => this.deps.onChange(absolutePath)
    watcher.on('add', emitChange)
    watcher.on('change', emitChange)
    watcher.on('unlink', emitChange)
    // One file's watch failing is a degraded corner of one panel's live
    // reload, never a reason to crash main (RD R8) -- swallow and let the
    // next register() (the panel resubscribing) try again.
    watcher.on('error', () => this.watchers.delete(absolutePath))

    this.watchers.set(absolutePath, watcher)
  }

  /** Tears the dedicated instance for `absolutePath` down -- called on the last unsubscribe. No leak: the chokidar instance is closed, not just dereferenced. */
  async teardown(absolutePath: string): Promise<void> {
    const watcher = this.watchers.get(absolutePath)
    if (!watcher) return
    this.watchers.delete(absolutePath)
    await watcher.close()
  }

  /** Closes every open instance (app shutdown). */
  async stopAll(): Promise<void> {
    await Promise.all([...this.watchers.keys()].map((path) => this.teardown(path)))
  }

  /** Whether `absolutePath` currently has a registered instance (test/inspection seam). */
  isRegistered(absolutePath: string): boolean {
    return this.watchers.has(absolutePath)
  }

  /**
   * Safety for a renderer-supplied absolute path -- the same discipline
   * `SourceWatcherManager.isAllowedRoot` applies, one level down (tightened
   * by R-H1, d16-desktop-punch-list, for parity with that same fix): must
   * be an absolute, existing FILE that is neither the cfab-dir store nor
   * inside it, AND within one of the CLI-resolved project roots
   * (`ProjectRootCache`). A `file:` event carries no content (only that the
   * path changed), so this guards the watch surface, not a read; the
   * actual containment-to-a-resolved-root read guard lives in
   * `sourceRootReader.ts`.
   */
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
