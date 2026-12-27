// Watches a folder that may not exist yet, or that goes away and comes back.

import { statSync, watch as watchPath } from 'node:fs'
import { dirname } from 'node:path'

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
}

export class FolderWatch {
  private readonly folder: string
  private readonly start: StartWatch
  private readonly hooks: FolderWatchHooks
  private open: { watch: OpenWatch; path: string; identity: string | null } | null = null

  constructor(folder: string, start: StartWatch, hooks: FolderWatchHooks) {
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
    this.close()
    try {
      const watch = this.start(path, (name) => this.changed(path, name), () => this.failed())
      this.open = { watch, path, identity }
    } catch {
      // Gone again since it was looked at; the next look finds it or its parent.
    }
    return true
  }

  close(): void {
    this.open?.watch.close()
    this.open = null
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
    this.close()
    this.refresh()
    this.hooks.onWhole()
  }
}
