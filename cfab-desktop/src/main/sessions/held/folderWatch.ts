// Watches a folder that may not exist yet, or that goes away and comes back.

import { statSync, watch as watchPath } from 'node:fs'
import { dirname } from 'node:path'
import type { Clock } from './clock'
import { WATCH_AGAIN_EVERY_MS } from './limits'

export interface OpenWatch {
  close(): void
}

/** Starts one watch. It throws when the folder is missing. */
export type StartWatch = (
  folder: string,
  onEvent: (name: string | null) => void,
  onError: () => void
) => OpenWatch

export const systemWatch: StartWatch = (folder, onEvent, onError) => {
  const watcher = watchPath(folder, (_event, name) => onEvent(name))
  watcher.on('error', onError)
  return watcher
}

function identityOf(folder: string): string | null {
  try {
    const found = statSync(folder)
    return found.isDirectory() ? `${found.dev}:${found.ino}` : null
  } catch {
    return null
  }
}

export interface FolderWatchHooks {
  /** Something with this name changed in the folder. */
  onName(name: string): void
  /** Everything may have changed: the folder appeared, went away, or the watch failed. */
  onWhole(): void
  /** Called again and again while nothing can be watched, so that the folder can be read instead. */
  onUnwatched?(): void
}

export class FolderWatch {
  private readonly folder: string
  private readonly start: StartWatch
  private readonly hooks: FolderWatchHooks
  private readonly clock: Clock
  private stopRetry: (() => void) | null = null
  private saidWhy: string | null = null
  private open: { watch: OpenWatch; path: string; identity: string | null } | null = null

  constructor(folder: string, start: StartWatch, clock: Clock, hooks: FolderWatchHooks) {
    this.clock = clock
    this.folder = folder
    this.start = start
    this.hooks = hooks
  }

  /** Follows the folder, or the nearest one above it that exists. True when what is watched has changed. */
  refresh(): boolean {
    let path = this.folder
    let identity = identityOf(path)
    while (identity === null && dirname(path) !== path) {
      path = dirname(path)
      identity = identityOf(path)
    }
    if (this.open?.path === path && this.open.identity === identity) return false
    this.letGo()
    try {
      const watch = this.start(path, (name) => this.changed(path, name), () => this.failed())
      this.open = { watch, path, identity }
      this.stopRetry?.()
      this.stopRetry = null
      this.saidWhy = null
    } catch (error) {
      this.tryLater(path, (error as NodeJS.ErrnoException).code ?? 'unknown')
    }
    return true
  }

  close(): void {
    this.stopRetry?.()
    this.stopRetry = null
    this.letGo()
  }

  private letGo(): void {
    this.open?.watch.close()
    this.open = null
  }

  /** A computer can run out of watches. Only a folder that went away since it was looked at is not worth a line. */
  private tryLater(path: string, why: string): void {
    if (why !== 'ENOENT' && why !== this.saidWhy) console.warn(`[sessions] ${path} cannot be watched (${why}); it is read every few seconds instead`)
    this.saidWhy = why
    this.stopRetry ??= this.clock.after(WATCH_AGAIN_EVERY_MS, () => {
      this.stopRetry = null
      this.refresh()
      if (this.open) this.hooks.onWhole()
      else this.hooks.onUnwatched?.()
    })
  }

  private changed(path: string, name: string | null): void {
    if (path !== this.folder) {
      if (this.refresh()) this.hooks.onWhole()
      return
    }
    // A folder that was removed reports itself by its own name, like a file in it would.
    if (identityOf(this.folder) !== this.open?.identity) {
      this.refresh()
      this.hooks.onWhole()
    } else if (name === null) this.hooks.onWhole()
    else this.hooks.onName(name)
  }

  private failed(): void {
    this.letGo()
    this.refresh()
    this.hooks.onWhole()
  }
}
