// Detects a branch switch from the manifest's `active_branch` and `generation` alone. Watching through the store
// symlink cannot work: an atomic swap raises no events, as watches stay on the old target's files.

import { realpathSync } from 'node:fs'
import chokidar, { type FSWatcher } from 'chokidar'
import { checkManifest } from '../store/manifest'
import { manifestJsonPath } from '../store/pathResolver'
import type { CliProgressPayload } from '../../shared/ipc'

/** Swallows straggling file events for a moment after a branch switch has fired `store:reloaded`. */
const SUPPRESSION_TAIL_MS = 1000

export interface BranchWatcherDeps {
  getCfabDir: () => Promise<string>
  /**
   * The manifest's branch or generation changed. `branchChanged` is false for a generation bump from an ordinary
   * CLI write.
   */
  onReload: (info: { branchChanged: boolean }) => void
  onSuppressStart: () => void
  onSuppressEnd: () => void
  /** Without a manifest, branch switches cannot be detected. */
  onManifestAbsent: () => void
  onManifestPresent: () => void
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
  /** `${active_branch}::${generation}` of the last manifest seen. */
  private lastKey: string | null = null
  private lastBranch: string | null = null
  private manifestAbsent = false

  constructor(deps: BranchWatcherDeps) {
    this.deps = deps
  }

  async start(): Promise<void> {
    await this.stop()
    const cfabDir = await this.deps.getCfabDir()

    // Read the baseline first: chokidar reports only files that exist, so a missing manifest would go unnoticed.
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
    // `followSymlinks: false` as for the content tree. The caller reads the manifest itself.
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

    // An `unsupported` manifest still says which branch is active.
    const manifest = result.manifest
    const branch = manifest?.active_branch ?? ''
    const key = `${branch}::${manifest?.generation ?? ''}`

    if (this.lastKey === null) {
      // The first sight of a manifest is the baseline, not a switch.
      this.lastKey = key
      this.lastBranch = branch
      return false
    }
    if (key === this.lastKey) {
      return false
    }

    // Suppression is for the event storm of a real switch only. A CLI write bumps `generation` on the same branch,
    // and suppressing then would drop that write's own activity entries.
    const branchChanged = branch !== this.lastBranch
    this.lastKey = key
    this.lastBranch = branch

    if (branchChanged) {
      this.deps.onProgress?.({ phase: 'branch-switching', message: 'Switching branch…' })
      // Suppress before firing the reload, so no stale event can race a subscriber's re-read.
      this.deps.onSuppressStart()
      this.deps.onReload({ branchChanged: true })
      setTimeout(() => {
        this.deps.onSuppressEnd()
        this.deps.onProgress?.({ phase: 'branch-switch-done' })
      }, SUPPRESSION_TAIL_MS)
    } else {
      this.deps.onReload({ branchChanged: false })
    }
    return true
  }

  private handleAbsent(): void {
    if (this.manifestAbsent) return
    this.manifestAbsent = true
    // A manifest that reappears starts a new baseline.
    this.lastKey = null
    this.lastBranch = null
    this.deps.onManifestAbsent()
  }
}
