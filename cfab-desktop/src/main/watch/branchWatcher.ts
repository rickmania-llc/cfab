// The branch clean-reload special case (RD d4-watcher-topics R3) -- the
// single highest-risk requirement, implemented **exactly** as the grail and
// handoff §6 mandate. Watches only `manifest.json`'s `active_branch`/
// `generation` fields as the branch trigger; **never** relies on chokidar
// symlink traversal to detect a switch (cli-contract grail C6: a
// `followSymlinks:true` watch over `~/.cfab/**` sees **zero** events on
// the atomic symlink swap -- watches stay bound to the old target's
// inodes). On a flip, suppresses the incremental storm and emits a single
// `store:reloaded`; with no manifest at all, degrades explicitly rather
// than falling back to symlink polling.

import { realpathSync } from 'node:fs'
import chokidar, { type FSWatcher } from 'chokidar'
import { checkManifest } from '../store/manifest'
import { manifestJsonPath } from '../store/pathResolver'
import type { CliProgressPayload } from '../../shared/ipc'

/**
 * How long the suppression window holds *after* emitting `store:reloaded` --
 * swallows any straggler incremental fs events the symlink swap / subsequent
 * bulk reads might still produce underneath the main content watch. Not
 * itself load-bearing for detection (the manifest write is the sole
 * trigger, RD "Chokidar Configuration & Branch-Detection Discipline") --
 * just a tunable tail so the "one `store:reloaded`, no storm" acceptance
 * criterion holds even if a few more content-file events land a moment
 * after the manifest flip.
 */
const SUPPRESSION_TAIL_MS = 1000

export interface BranchWatcherDeps {
  getCfabDir: () => Promise<string>
  /**
   * A branch/generation flip was detected -- fire the single `store:reloaded`
   * (+ drive the cache/manifest recheck). `branchChanged` distinguishes an
   * actual `active_branch` switch from a same-branch reload driven only by a
   * `generation` bump (a routine CLI write), so the activity feed can label
   * its divider correctly (D:14).
   */
  onReload: (info: { branchChanged: boolean }) => void
  /** Begin swallowing incremental topic events for the suppression window. */
  onSuppressStart: () => void
  /** End the suppression window. */
  onSuppressEnd: () => void
  /** The manifest just became absent (or was absent at startup) -- branch auto-reload is unavailable. */
  onManifestAbsent: () => void
  /** The manifest is present again after having been absent. */
  onManifestPresent: () => void
  /** The `cli:progress` signal for the switch lifecycle (StatusBar spinner). */
  onProgress?: (payload: CliProgressPayload) => void
}

/** Through the store symlink, chokidar never reports a manifest that did not exist when the watch began. */
function realStoreDir(cfabDir: string): string {
  try {
    return realpathSync(cfabDir)
  } catch {
    return cfabDir
  }
}

export class BranchWatcher {
  private readonly deps: BranchWatcherDeps
  private watcher: FSWatcher | null = null
  /** `${active_branch}::${generation}` of the last-observed manifest, or `null` before any observation. */
  private lastKey: string | null = null
  /** Just the `active_branch` of the last-observed manifest (tracked alongside `lastKey` so a reload can report whether the branch itself actually changed vs. a generation-only bump). */
  private lastBranch: string | null = null
  private manifestAbsent = false

  constructor(deps: BranchWatcherDeps) {
    this.deps = deps
  }

  async start(): Promise<void> {
    await this.stop()
    const cfabDir = await this.deps.getCfabDir()

    // Establish the baseline synchronously, before the watcher exists --
    // chokidar's `add` only fires once a file exists, so a store with no
    // manifest at all (D:1 not yet run) would otherwise never reach the
    // absent-manifest degraded mode until/unless the file later appears.
    await this.handleManifestChange(cfabDir)
    this.watcher = this.openWatch(cfabDir)
  }

  /**
   * A branch switch swaps the store symlink, so the watch stays on the old
   * branch's manifest and never sees the new one being written. Whoever ran
   * the switch calls this to rebind the watch and compare the manifest now.
   */
  async recheck(): Promise<void> {
    const stale = this.watcher
    if (!stale) return
    const cfabDir = await this.deps.getCfabDir()
    if (this.watcher !== stale) return
    this.watcher = this.openWatch(cfabDir)
    await stale.close()
    const hadBaseline = this.lastKey !== null
    const reloaded = await this.handleManifestChange(cfabDir)
    // A manifest that is missing on either side of the switch gives nothing to compare, yet the store did change.
    if (!reloaded && (!hadBaseline || this.lastKey === null)) this.deps.onReload({ branchChanged: false })
  }

  private openWatch(cfabDir: string): FSWatcher {
    // R3/grail C6: `followSymlinks: false` is non-negotiable, same as the
    // main content tree -- never rely on symlink traversal for anything
    // touching branch/switch detection. `ignoreInitial: true` because the
    // caller reads the manifest itself.
    const watcher = chokidar.watch(manifestJsonPath(realStoreDir(cfabDir)), {
      followSymlinks: false,
      ignoreInitial: true,
      depth: 0
    })

    watcher.on('add', () => void this.handleManifestChange(cfabDir))
    watcher.on('change', () => void this.handleManifestChange(cfabDir))
    watcher.on('unlink', () => this.handleAbsent())
    return watcher
  }

  async stop(): Promise<void> {
    if (this.watcher) {
      const current = this.watcher
      this.watcher = null
      await current.close()
    }
  }

  /** Resolves true when it fired a reload, so `recheck` can tell a detected switch from a missed one. */
  private async handleManifestChange(cfabDir: string): Promise<boolean> {
    const result = await checkManifest(cfabDir)
    if (result.state === 'absent') {
      this.handleAbsent()
      return false
    }

    if (this.manifestAbsent) {
      this.manifestAbsent = false
      this.deps.onManifestPresent()
    }

    // `unsupported` (a manifest that parses but names an unrecognized
    // schema version, R5) still carries a usable `active_branch`/
    // `generation` -- branch detection doesn't need R5's version gate to
    // hold, only R5's *content reads* do.
    const manifest = result.manifest
    const branch = manifest?.active_branch ?? ''
    const key = `${branch}::${manifest?.generation ?? ''}`

    if (this.lastKey === null) {
      // First observation (startup, or the manifest just reappeared after
      // being absent) establishes the baseline -- never itself a switch.
      this.lastKey = key
      this.lastBranch = branch
      return false
    }
    if (key === this.lastKey) {
      // A manifest write that doesn't change active_branch/generation
      // (e.g. an unrelated field touched) is not a switch.
      return false
    }

    // Distinguish an ACTUAL branch switch from a same-branch reload driven
    // only by a `generation` bump. A routine planner/factory write bumps
    // `generation` (for cache coherence) WITHOUT changing `active_branch` --
    // and its own incremental activity entries (e.g. "quest ... updated") are
    // exactly what the feed should show. Suppression exists solely to swallow
    // the stale-branch event STORM during a real switch; applying it to a
    // same-branch bump wrongly DISCARDS those entries (the coalescer drops
    // mid-flight batches on suppress), so a finished shard shows nothing.
    const branchChanged = branch !== this.lastBranch
    this.lastKey = key
    this.lastBranch = branch

    if (branchChanged) {
      this.deps.onProgress?.({ phase: 'branch-switching', message: 'Switching branch…' })
      // Suppress the stale-branch storm BEFORE firing reload, so nothing
      // fanned out here can race a subscriber's clean re-read.
      this.deps.onSuppressStart()
      this.deps.onReload({ branchChanged: true })
      setTimeout(() => {
        this.deps.onSuppressEnd()
        this.deps.onProgress?.({ phase: 'branch-switch-done' })
      }, SUPPRESSION_TAIL_MS)
    } else {
      // Same-branch generation bump: re-read caches (blanket invalidation is
      // preserved), but NO suppression -- let the incremental activity entries
      // for this write flow through to the feed.
      this.deps.onReload({ branchChanged: false })
    }
    return true
  }

  private handleAbsent(): void {
    if (this.manifestAbsent) return
    this.manifestAbsent = true
    // A reappearing manifest should establish a fresh baseline, not be
    // compared against whatever branch/generation was last seen before it
    // vanished.
    this.lastKey = null
    this.lastBranch = null
    this.deps.onManifestAbsent()
  }
}
