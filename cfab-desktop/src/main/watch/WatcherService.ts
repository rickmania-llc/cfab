// Watches the store's content folders, turns file events into topics, coalesces them and fans them out. No raw
// chokidar event or fs error reaches a renderer.

import chokidar, { type FSWatcher } from 'chokidar'
import type { WebContents } from 'electron'
import { existsSync } from 'node:fs'
import { join, relative, sep } from 'node:path'
import { classifyPath } from './topicMap'
import { Coalescer, type CoalescedEmission, type CoalescerOptions } from './coalescer'
import { SubscriptionRegistry } from './subscriptions'
import { OpenFileWatcherManager, SourceWatcherManager } from './sourceWatcher'
import { GitWatcherManager, type GitWatchDirs } from './gitWatcher'
import { BranchWatcher } from './branchWatcher'
import { reopenNeeded, snapshotTreeIdentity, type TreeIdentity } from './treeIdentity'
import { watchForNewTrees } from './newTrees'
import { ownActivityEntry, toCorrelationInput } from './activityClassifier'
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

/** `manifest.json` is left to `branchWatcher.ts`. */
const WATCHED_SUBDIRS = ['planning', 'knowledge', 'factory', 'backlogs'] as const

/** A pause that lets a flapping filesystem, such as an unavailable mount, settle before the watch is retried. */
const RECOVERY_BACKOFF_MS = 2000

export type CoalescedEventHandler = (event: TopicEvent) => void

export interface WatcherServiceDeps {
  /** Read on every (re)start, so a new cfab directory override applies without restarting the app. */
  getCfabDir: () => Promise<string>
  /** Called once per topic, after debounce and burst coalescing. */
  onCoalescedEvent: CoalescedEventHandler
  /** A path that maps to no topic. Not an error. */
  onUnclassified?: (relPath: string) => void
  onWatchError?: (err: unknown) => void
  coalescerOptions?: CoalescerOptions
  /** Called before every `store:reloaded` broadcast: a manual refresh or a manifest reload. */
  onManualRefresh?: () => void
  /** Called for each coalesced topic, so the store reader can drop what it cached. */
  onEntityInvalidate?: (topic: string) => void
  /** Feeds the correlation of watcher events with sessions. */
  onCorrelationInput?: (input: ActivityCorrelationInput) => void
  /** The project roots the CLI knows; source and file watches are allowed only inside them. */
  getProjectRoots: () => Promise<string[]>
  /** Resolves a root's git metadata dirs for the `git:{projectId}` watch; omitted, git topics never fire. */
  gitWatchDirs?: (root: string) => Promise<GitWatchDirs | null>
}

/** Git metadata topics only refresh git views: they are not store activity and invalidate no store cache. */
const GIT_TOPIC_PREFIX = 'git:'

/**
 * The watch over `{cfabDir}/{planning,knowledge,factory,backlogs}`. The manifest and the on-demand source, file and git
 * watches are separate instances.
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
  private stopLooking: (() => void) | null = null
  private cfabDir: string | null = null
  private recoveryTimer: ReturnType<typeof setTimeout> | null = null
  private treeIdentity: TreeIdentity | null = null
  private reopenInFlight: Promise<void> | null = null
  private reopenRequested = false
  /**
   * A coalesced emission carries no `entityRef`, so the last one seen for its topic is kept here. It is only a
   * coarse hint, so last write wins.
   */
  private readonly pendingEntityRefs = new Map<string, EntityRef>()
  /** The same for the activity entry, which names what the topic itself is about and not what lies below it. */
  private readonly ownEntityRefs = new Map<string, EntityRef>()
  /** Runs that have finished and had their run-scoped subscription released. */
  private readonly factoryRunTracker = new FactoryRunReleaseTracker()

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
        // No entityRef: a source file is not a store entity.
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
    this.stopLooking?.()
    this.stopLooking = null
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
   * Separate from `start()` so that recovery rebuilds only this watcher and open source and file watches survive.
   */
  private async openMainWatcher(): Promise<void> {
    if (!this.cfabDir) return
    const cfabDir = this.cfabDir
    this.stopLooking?.()
    this.treeIdentity = await snapshotTreeIdentity(cfabDir)
    const missing = WATCHED_SUBDIRS.filter((dir) => !existsSync(join(cfabDir, dir)))
    this.stopLooking = watchForNewTrees(
      cfabDir, missing, (tree) => this.watcher?.add(tree), (paths) => paths.forEach((path) => this.handleRawEvent(path))
    )
    const watchPaths = WATCHED_SUBDIRS.filter((dir) => this.stopLooking === null || !missing.includes(dir)).map((dir) => join(cfabDir, dir))

    // Never rely on symlinks: chokidar sees nothing when the `~/.cfab` link is swapped atomically.
    // `ignoreInitial` keeps a (re)start from looking like a burst of writes.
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
   * Makes every renderer re-read, for when live updates are degraded. Pending events are delivered first, unlike
   * at a branch switch. It clears `degraded`, not `manifest-absent`: a re-read cannot bring back a manifest.
   */
  refresh(): void {
    this.coalescer.flushAll()
    if (this.health === 'degraded') this.setHealth('ok')
    this.broadcastReload()
  }

  /** The code that ran a branch switch reports it here, so that it shows at once and not at the next look. */
  recheckBranch(): Promise<void> {
    return this.branchWatcher.recheck()
  }

  /** Without `info` this is a manual refresh, which is never a branch switch. */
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
      // Each ancestor topic has its own debounce window, so every level of subscriber is told.
      for (const topic of classified.topics) {
        const isOwn = topic === classified.topics[0]
        if (classified.entityRef) this.pendingEntityRefs.set(topic, classified.entityRef)
        if (classified.entityRef && isOwn) this.ownEntityRefs.set(topic, classified.entityRef)
        this.coalescer.record(topic, isOwn)
      }
    } catch (err) {
      this.handleWatchError(err)
    }
  }

  private handleCoalescedEmission(emission: CoalescedEmission): void {
    const entityRef = this.pendingEntityRefs.get(emission.topic)
    this.pendingEntityRefs.delete(emission.topic)
    const own = { count: emission.own, entityRef: this.ownEntityRefs.get(emission.topic) }
    this.ownEntityRefs.delete(emission.topic)
    const event: TopicEvent = {
      topic: emission.topic as TopicName,
      count: emission.count,
      reread: emission.reread,
      entityRef
    }
    this.subscriptions.fanOut(emission.topic, event)
    if (emission.topic.startsWith(GIT_TOPIC_PREFIX)) return

    this.deps.onEntityInvalidate?.(event.topic)
    const entry = ownActivityEntry(event, own)
    if (entry) this.subscriptions.broadcastToAll('activity:entry', entry)
    this.deps.onCorrelationInput?.(toCorrelationInput(event))

    const runId = runScopedTopicRunId(event.topic)
    if (runId && !this.factoryRunTracker.isReleased(runId)) {
      void this.checkFactoryRunRelease(runId, event.topic)
    }

    this.deps.onCoalescedEvent(event)
  }

  /**
   * Releases a run's subscription the first time its file on disk shows a finished status. A failed read is
   * ignored: the run's next event tries again.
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
      // The next event for this run tries again.
    }
  }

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

  setSuppressed(suppressed: boolean): void {
    this.coalescer.setSuppressed(suppressed)
    // The coalescer drops pending batches when suppression starts, so drop their entityRefs too, or a stale one
    // would attach to a later event on the same topic.
    if (suppressed) {
      this.pendingEntityRefs.clear()
      this.ownEntityRefs.clear()
    }
  }
}
