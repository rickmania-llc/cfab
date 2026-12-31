import { existsSync, watch, type FSWatcher } from 'node:fs'
import { readdir } from 'node:fs/promises'
import { join } from 'node:path'

/** Lets the watch of a new folder begin before its files are listed, so that a file is in the one or in the other. */
const SETTLE_MS = 300

/**
 * Tells of each of *names* that appears in *dir*, once and with the files that are in it by then. chokidar itself loses
 * a missing folder when it waits for several in the same place. Nothing when *dir* cannot be watched.
 */
export function watchForNewTrees(dir: string, names: readonly string[], onNew: (tree: string) => void, onFiles: (paths: string[]) => void): (() => void) | null {
  const missing = new Set(names)
  const timers = new Set<ReturnType<typeof setTimeout>>()
  let watcher: FSWatcher
  const look = (): void => {
    for (const name of missing) {
      const tree = join(dir, name)
      if (!existsSync(tree)) continue
      missing.delete(name)
      onNew(tree)
      const timer = setTimeout(() => {
        timers.delete(timer)
        void readdir(tree, { recursive: true, withFileTypes: true }).then(
          (entries) => onFiles(entries.filter((entry) => entry.isFile()).map((entry) => join(entry.parentPath, entry.name))), () => undefined
        )
      }, SETTLE_MS)
      timers.add(timer)
    }
    if (missing.size === 0) watcher.close()
  }
  try {
    watcher = watch(dir, look)
  } catch {
    return null
  }
  watcher.on('error', () => watcher.close())
  look()
  return () => {
    watcher.close()
    for (const timer of timers) clearTimeout(timer)
  }
}
