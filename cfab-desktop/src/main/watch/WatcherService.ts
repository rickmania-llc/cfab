// The main-process WatcherService (RD d4-watcher-topics R1) -- the sole
// owner of every chokidar watcher over the cfab-dir's raw JSON/markdown
// content subtree. Classifies each raw fs event into the panel-catalog §6
// topic model (topicMap.ts) and forwards the classified event onward; never
// lets a raw chokidar event object, an absolute inode path outside the
// store/source roots, or an fs error reach a renderer (handoff §3.1/§9;
// D:2/D13 security posture).
//
// Built incrementally across the plan's steps: this file lands the chokidar
// ownership + classification pipeline (step 2, R1). Debounce/burst
// coalescing (step 3, R2), the subscription/IPC fan-out + on-demand
// source-root watching (step 4, R4), the branch special case (step 6, R3),
// the downstream-feed wiring (step 7, R7), the degraded-state machine (step
// 8, R8), and the factory run-topic semantics (step 9, R9) are layered onto
// this same class as those modules land -- see each requirement's own
// commit for what was added here.

import chokidar, { type FSWatcher } from 'chokidar'
import type { WebContents } from 'electron'
import { join, relative, sep } from 'node:path'
import { classifyPath } from './topicMap'
import { Coalescer, type CoalescerOptions } from './coalescer'
import { SubscriptionRegistry } from './subscriptions'
import { OpenFileWatcherManager, SourceWatcherManager } from './sourceWatcher'
import { GitWatcherManager, type GitWatchDirs } from './gitWatcher'
import { BranchWatcher } from './branchWatcher'
import { reopenNeeded, snapshotTreeIdentity, type TreeIdentity } from './treeIdentity'
import { toActivityEntry, toCorrelationInput } from './activityClassifier'
import { FactoryRunReleaseTracker, runScopedTopicRunId } from './factoryTopics'
import { getRun as getFactoryRun } from '../store/loaders/factory'
import type {
  ActivityCorrelationInput,
  EntityRef,
  TopicEvent,
  TopicName,
  WatcherHealth,
  WatcherStatus
} from '../../shared/types/topics'

/** The three content roots this feature watches (mirrors D:3's read scope; `manifest.json` is `branchWatcher.ts`'s alone, R3). */
const WATCHED_SUBDIRS = ['planning', 'knowledge', 'factory'] as const

/**
 * Backoff (ms) before attempting to re-establish the main content watcher
 * after a chokidar `error` (R8: "watcher failure -> ... recoverable"). Not
 * load-bearing for correctness, just gives a flapping fs (e.g. a
 * transiently unavailable mount) room to settle before retrying.
 */
const RECOVERY_BACKOFF_MS = 2000

export type CoalescedEventHandler = (event: TopicEvent) => void

export interface WatcherServiceDeps {
  /**
   * Resolves the current store root -- called fresh on every `start()` (RD
   * R1: "honor the SettingsStore cfab-dir override"), mirroring
   * `StoreReader`'s own `getCfabDir` convention so a live
   * `SettingsStore.set({cfabDirOverride})` takes effect on the next
   * `restart()`, no app restart needed.
   */
  getCfabDir: () => Promise<string>
  /**
   * Called once per topic, after debounce + burst coalescing (R2) --
   * subscriptions/IPC fan-out (R4) attaches here.
   */
  onCoalescedEvent: CoalescedEventHandler
  /**
   * Called for a change under a never-classify basename or an otherwise
   * unclassifiable path -- not an error, just "nothing subscribes to this."
   * Surfaced as a seam for R8's malformed/unclassifiable-event accounting.
   */
  onUnclassified?: (relPath: string) => void
  /** Called on a chokidar watcher error (R8's degraded-state trigger). */
  onWatchError?: (err: unknown) => void
  /** Tunable debounce/burst-threshold constants (R2) -- never hard-wired into classification. */
  coalescerOptions?: CoalescerOptions
  /** Called on `refresh()` (R8) -- the seam D:3's `StoreReader.invalidateAll()`/manifest recheck wires into (R7). */
  onManualRefresh?: () => void
  /**
   * Called once per coalesced topic event (R7) -- the seam D:3's exposed
   * `StoreReader.invalidate(topic)` cache-invalidation hook wires into.
   * `store:reloaded`'s `invalidateAll()` goes through `onManualRefresh`
   * instead (shared with R8's manual-refresh path via `broadcastReload`).
   */
  onEntityInvalidate?: (topic: string) => void
  /**
   * Called once per coalesced topic event (R7) with the SessionRegistry
   * correlation-input shape -- D:6 (not built by this feature) wires into
   * this to correlate a watcher event under a session's attached entity.
   */
  onCorrelationInput?: (input: ActivityCorrelationInput) => void
  /**
   * R-H1 (d16-desktop-punch-list): resolves the CLI-authoritative set of
   * legitimate project source roots (`CliInvoker.listProjects`,
   * `main/index.ts`) -- threaded through to `SourceWatcherManager`/
   * `OpenFileWatcherManager`'s own `getProjectRoots` dep, tightening their
   * `isAllowedRoot`/`isAllowedFile` allow-lists.
   */
  getProjectRoots: () => Promise<string[]>
  /** Resolves a root's git metadata dirs for the `git:{projectId}` watch; omitted, git topics never fire. */
  gitWatchDirs?: (root: string) => Promise<GitWatchDirs | null>
}

/** Git metadata topics only refresh git views: they are not store activity and invalidate no store cache. */
const GIT_TOPIC_PREFIX = 'git:'

/**
 * Owns the always-on chokidar watch tree over `{cfabDir}/{planning,
 * knowledge, factory}`. Deliberately excludes `manifest.json` (watched
 * separately, R3) and the on-demand `source:{projectId}` roots (a distinct
 * per-root instance, `sourceWatcher.ts`, R1/R4) -- this class is the *store*
 * watcher only.
 */
export class WatcherService {
  private readonly deps: WatcherServiceDeps
  private readonly coalescer: Coalescer
  private readonly subscriptions: SubscriptionRegistry
  private readonly sourceWatcher: SourceWatcherManager
  private readonly openFileWatcher: OpenFileWatcherManager
  private readonly gitWatcher: GitWatcherManager
  private readonly branchWatcher: BranchWatcher
  private watcher: FSWatcher | null = null
  private cfabDir: string | null = null
  private recoveryTimer: ReturnType<typeof setTimeout> | null = null
  private treeIdentity: TreeIdentity | null = null
  private reopenInFlight: Promise<void> | null = null
  private reopenRequested = false
  /**
   * Last-known entityRef per pending topic, so the coalesced emission (which
   * only carries a topic/count/reread, R2) can still carry a representative
   * `entityRef` (R4's payload shape) -- last-write-wins across a coalesced
   * batch is correct here: `entityRef` is a coarse hint for downstream
   * correlation (R7), never a replay log.
   */
  private readonly pendingEntityRefs = new Map<string, EntityRef>()
  /** R9: which runs have already reached a terminal status and had their run-scoped watch released. */
  private readonly factoryRunTracker = new FactoryRunReleaseTracker()

  // R8's degraded-state machine seam -- populated in full once the rest of
  // the pipeline exists (R1-R7); tracked here from the start since
  // `handleWatchError`/chokidar's `error` event both need somewhere to
  // report into.
  private health: WatcherHealth = 'ok'
  private statusMessage: string | undefined
  private statusSince = Date.now()

  constructor(deps: WatcherServiceDeps) {
    this.deps = deps
    this.coalescer = new Coalescer(
      (emission) => this.handleCoalescedEmission(emission),
      deps.coalescerOptions
    )
    this.subscriptions = new SubscriptionRegistry({
      onFirstAttach: (projectId, root) => {
        void this.sourceWatcher.register(projectId, root)
      },
      onLastDetach: (projectId) => {
        void this.sourceWatcher.teardown(projectId)
      },
      onFirstFileAttach: (absolutePath) => {
        void this.openFileWatcher.register(absolutePath)
      },
      onLastFileDetach: (absolutePath) => {
        void this.openFileWatcher.teardown(absolutePath)
      },
      onFirstGitAttach: (projectId, root) => {
        void this.gitWatcher.register(projectId, root)
      },
      onLastGitDetach: (projectId) => {
        void this.gitWatcher.teardown(projectId)
      }
    })
    this.sourceWatcher = new SourceWatcherManager({
      getCfabDir: this.deps.getCfabDir,
      getProjectRoots: this.deps.getProjectRoots,
      onChange: (projectId) => {
        const topic = `source:${projectId}`
        this.pendingEntityRefs.set(topic, { kind: 'source-root', id: projectId })
        this.coalescer.record(topic)
      }
    })
    this.openFileWatcher = new OpenFileWatcherManager({
      getCfabDir: this.deps.getCfabDir,
      getProjectRoots: this.deps.getProjectRoots,
      onChange: (absolutePath) => {
        // No entityRef: a source file is not a store entity. The code-viewer's
        // `file:{absolutePath}` subscription (RD R2) is the sole consumer;
        // it carries its own frozen queryKey (useTopic's `queryKeys` option).
        this.coalescer.record(`file:${absolutePath}`)
      }
    })
    this.gitWatcher = new GitWatcherManager({
      resolveDirs: async (root) => (this.deps.gitWatchDirs ? this.deps.gitWatchDirs(root) : null),
      onChange: (projectId) => this.coalescer.record(`${GIT_TOPIC_PREFIX}${projectId}`)
    })
    this.branchWatcher = new BranchWatcher({
      getCfabDir: this.deps.getCfabDir,
      onSuppressStart: () => this.setSuppressed(true),
      onSuppressEnd: () => this.setSuppressed(false),
      onReload: (info) => this.broadcastReload(info),
      onManifestAbsent: () =>
        this.setHealth('manifest-absent', 'store manifest.json is absent -- branch auto-reload unavailable'),
      onManifestPresent: () => {
        if (this.health === 'manifest-absent') this.setHealth('ok')
      },
      onProgress: (payload) => this.subscriptions.broadcastToAll('cli:progress', payload)
    })
  }

  /** (Re)starts the watch tree against the current cfab-dir override. Safe to call again after a `SettingsStore` change. */
  async start(): Promise<void> {
    await this.stop()

    this.cfabDir = await this.deps.getCfabDir()
    await this.openMainWatcher()

    // R3: manifest.json is watched by a wholly separate instance, never
    // folded into the tree above.
    await this.branchWatcher.start()
  }

  /** For a store that setup created or moved: unlike start(), keeps the open panels' source, file and git watches, which only register on a topic's first subscriber. */
  async restartStoreTree(): Promise<void> {
    await this.reopenInFlight?.catch(() => undefined)
    this.treeIdentity = null
    if (this.recoveryTimer) {
      clearTimeout(this.recoveryTimer)
      this.recoveryTimer = null
    }
    if (this.watcher) {
      const current = this.watcher
      this.watcher = null
      await current.close()
    }
    await this.branchWatcher.stop()
    this.cfabDir = await this.deps.getCfabDir()
    await this.openMainWatcher()
    await this.branchWatcher.start()
  }

  async stop(): Promise<void> {
    this.treeIdentity = null
    if (this.recoveryTimer) {
      clearTimeout(this.recoveryTimer)
      this.recoveryTimer = null
    }
    if (this.watcher) {
      const current = this.watcher
      this.watcher = null
      await current.close()
    }
    await this.sourceWatcher.stopAll()
    await this.openFileWatcher.stopAll()
    await this.gitWatcher.stopAll()
    await this.branchWatcher.stop()
  }

  /**
   * Creates the main content-tree chokidar instance against the
   * already-resolved `this.cfabDir`. Split out of `start()` so recovery
   * (R8) can re-establish just this one watcher without tearing down
   * `sourceWatcher`'s independently-managed on-demand instances or
   * `branchWatcher`'s own state -- a main-tree failure/restart must not
   * silently drop an open `source:{projectId}` panel's watch.
   */
  private async openMainWatcher(): Promise<void> {
    if (!this.cfabDir) return
    const cfabDir = this.cfabDir
    const watchPaths = WATCHED_SUBDIRS.map((dir) => join(cfabDir, dir))
    this.treeIdentity = await snapshotTreeIdentity(cfabDir)

    // R1: chokidar's only owner. `followSymlinks: false` is non-negotiable
    // (RD "Chokidar Configuration & Branch-Detection Discipline") -- proven
    // to see zero events on the atomic `~/.cfab` symlink swap (grail C6),
    // so it must never be relied on for anything, including this always-on
    // content tree. `ignoreInitial: true`: a (re)start after a cfab-dir
    // change is not itself a burst of "writes" to classify/coalesce.
    this.watcher = chokidar.watch(watchPaths, {
      followSymlinks: false,
      ignoreInitial: true,
      persistent: true
    })

    this.watcher.on('add', (path) => this.handleRawEvent(path))
    this.watcher.on('change', (path) => this.handleRawEvent(path))
    this.watcher.on('unlink', (path) => this.handleRawEvent(path))
    this.watcher.on('error', (err: unknown) => {
      this.handleWatchError(err)
      this.scheduleRecovery()
    })
  }

  /**
   * R8: "watcher failure -> ... recoverable" -- after a real chokidar
   * failure (not a one-off malformed-event hiccup, which never reaches
   * here), retry establishing the main watcher after a backoff. Clears
   * `degraded` back to `ok` the moment a fresh watcher is created
   * successfully; keeps retrying (never gives up) on repeated failure.
   */
  private scheduleRecovery(): void {
    if (this.recoveryTimer) return
    this.recoveryTimer = setTimeout(() => {
      this.recoveryTimer = null
      void this.recoverMainWatcher()
    }, RECOVERY_BACKOFF_MS)
  }

  private async recoverMainWatcher(): Promise<void> {
    if (this.watcher) {
      const stale = this.watcher
      this.watcher = null
      try {
        await stale.close()
      } catch {
        // Already broken -- nothing more to clean up.
      }
    }
    try {
      await this.openMainWatcher()
      if (this.health === 'degraded') this.setHealth('ok')
    } catch (err) {
      this.handleWatchError(err)
      this.scheduleRecovery()
    }
  }

  // ---------------------------------------------------------------------
  // Subscription surface (R4) -- backs the `watch.*` IPC handlers
  // (`watchHandlers.ts`). `webContents` identifies the renderer to fan
  // events to; `opts.root` only matters for `source:{projectId}` topics.
  // ---------------------------------------------------------------------

  subscribe(topic: string, webContents: WebContents, opts?: { root?: string; holdAfterTerminal?: boolean }): string {
    return this.subscriptions.subscribe(topic, webContents, opts)
  }

  unsubscribe(subscriptionId: string): void {
    this.subscriptions.unsubscribe(subscriptionId)
  }

  status(): WatcherStatus {
    return { health: this.health, message: this.statusMessage, since: this.statusSince }
  }

  /**
   * Manual-refresh affordance (R8): forces every renderer to clean-re-read,
   * the same mechanism a branch switch uses, for when live updates are
   * degraded and per-topic invalidation can't be trusted. Unlike a branch
   * switch, a manual refresh flushes (delivers) whatever was already
   * pending rather than discarding it -- there is no "switch" superseding
   * it. Clears a `degraded` health (the user's explicit acknowledge-and-
   * retry action) but never `manifest-absent` -- a refresh cannot fix a
   * missing manifest file.
   */
  refresh(): void {
    this.coalescer.flushAll()
    if (this.health === 'degraded') this.setHealth('ok')
    this.broadcastReload()
  }

  /** The manifest watch cannot see a branch switch on its own, so the code that ran the switch reports it here. */
  recheckBranch(): Promise<void> {
    return this.branchWatcher.recheck()
  }

  /** Shared by `refresh()` (R8) and the branch special case (R3): drives the cache/manifest recheck and broadcasts the single global `store:reloaded` to every renderer regardless of subscription. A manual refresh (no `info`) is never a branch switch. */
  private broadcastReload(info: { branchChanged: boolean } = { branchChanged: false }): void {
    this.deps.onManualRefresh?.()
    this.subscriptions.broadcastToAll('store:reloaded', info)
    void this.reopenIfTreesMoved()
  }

  /** A swapped-in tree leaves chokidar on the old inode; a reload landing mid-check queues one more check. */
  private reopenIfTreesMoved(): Promise<void> {
    if (this.reopenInFlight) {
      this.reopenRequested = true
      return this.reopenInFlight
    }
    const run = async (): Promise<void> => {
      do {
        this.reopenRequested = false
        await this.reopenOnce()
      } while (this.reopenRequested)
    }
    this.reopenInFlight = run().finally(() => {
      this.reopenInFlight = null
    })
    return this.reopenInFlight
  }

  private async reopenOnce(): Promise<void> {
    if (!this.cfabDir || !this.watcher || !this.treeIdentity) return
    const current = await snapshotTreeIdentity(this.cfabDir)
    if (!reopenNeeded(this.treeIdentity, current)) return
    const stale = this.watcher
    this.watcher = null
    try {
      await stale.close()
    } catch {
      // A watcher on a vanished inode may already be broken; the fresh one replaces it either way.
    }
    if (this.treeIdentity === null || this.watcher !== null) return
    try {
      await this.openMainWatcher()
    } catch (err) {
      this.handleWatchError(err)
      this.scheduleRecovery()
    }
  }

  private handleRawEvent(absolutePath: string): void {
    if (!this.cfabDir) return
    try {
      const relPath = relative(this.cfabDir, absolutePath).split(sep).join('/')
      const classified = classifyPath(relPath)
      if (!classified) {
        this.deps.onUnclassified?.(relPath)
        return
      }
      // R2: route every ancestor topic through its own independent
      // debounce/coalescing window -- a burst on the most-specific topic
      // still bubbles a (separately coalesced) emission to each ancestor.
      for (const topic of classified.topics) {
        if (classified.entityRef) this.pendingEntityRefs.set(topic, classified.entityRef)
        this.coalescer.record(topic)
      }
    } catch (err) {
      // R8: a classification failure degrades (logged via onWatchError),
      // never crashes main -- mirrors D:3's "malformed store file -> typed
      // error, never a crash" discipline for the events side of the story.
      this.handleWatchError(err)
    }
  }

  private handleCoalescedEmission(emission: { topic: string; count: number; reread: boolean }): void {
    const entityRef = this.pendingEntityRefs.get(emission.topic)
    this.pendingEntityRefs.delete(emission.topic)
    const event: TopicEvent = {
      topic: emission.topic as TopicName,
      count: emission.count,
      reread: emission.reread,
      entityRef
    }
    this.subscriptions.fanOut(emission.topic, event)
    if (emission.topic.startsWith(GIT_TOPIC_PREFIX)) return

    // R7: drive the three downstream feeds from this one classified+
    // coalesced stream -- StoreReader cache invalidation, the activity
    // feed, and the SessionRegistry correlation-input shape.
    this.deps.onEntityInvalidate?.(event.topic)
    this.subscriptions.broadcastToAll('activity:entry', toActivityEntry(event))
    this.deps.onCorrelationInput?.(toCorrelationInput(event))

    // R9: a run-scoped topic firing is the trigger to check whether that
    // run just reached a terminal status -- if so, release its watch.
    const runId = runScopedTopicRunId(event.topic)
    if (runId && !this.factoryRunTracker.isReleased(runId)) {
      void this.checkFactoryRunRelease(runId, event.topic)
    }

    this.deps.onCoalescedEvent(event)
  }

  /**
   * R9: reads the run's current status (via D:3's `getRun` loader -- the
   * on-disk file is always the truth, R2) and releases the run-scoped
   * watch/subscription the moment it is first observed terminal, across
   * the FULL terminal set (never the retired web app's `completed_with_
   * findings`-omitting bug). A read failure here degrades silently (R8
   * discipline) -- the next coalesced event for this run gets another
   * chance to observe the release.
   */
  private async checkFactoryRunRelease(runId: string, topic: string): Promise<void> {
    if (!this.cfabDir) return
    try {
      const run = await getFactoryRun(this.cfabDir, runId)
      if (!run) return
      if (this.factoryRunTracker.observe(runId, run.status)) {
        this.subscriptions.releaseTopic(topic)
      }
    } catch {
      // Never crash main over a run-state read hiccup (R8).
    }
  }

  /** Shared malformed-event/watch-error path (R8): logs out via the injected hook and flips the observable health to `degraded`, never throws. */
  private handleWatchError(err: unknown): void {
    this.setHealth('degraded', err instanceof Error ? err.message : String(err))
    this.deps.onWatchError?.(err)
  }

  private setHealth(health: WatcherHealth, message?: string): void {
    if (this.health === health && this.statusMessage === message) return
    this.health = health
    this.statusMessage = message
    this.statusSince = Date.now()
  }

  /**
   * R3: swallow incremental topic events during a branch-switch window (the
   * switch fans a single `store:reloaded` instead) -- `branchWatcher.ts`
   * calls this across the suppression window.
   */
  setSuppressed(suppressed: boolean): void {
    this.coalescer.setSuppressed(suppressed)
    // W3: the coalescer discards its un-flushed pending topic batches when
    // suppression starts (`coalescer.setSuppressed(true)`), so those batches'
    // never-to-be-emitted emissions never consume-and-delete their staged
    // entityRefs here (see `handleCoalescedEmission`). Clearing the map in
    // lockstep prevents a stale pre-switch entityRef surviving the branch
    // switch and mis-attaching to the first post-switch coarse
    // (entityRef-less) emission on the same topic.
    if (suppressed) this.pendingEntityRefs.clear()
  }
}
