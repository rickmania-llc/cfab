export interface ReadGuard {
  start: (key: string) => () => boolean
}

/** Reads can finish out of order. Each check answers false once the key has moved on or a newer read was shown. */
export function createReadGuard(): ReadGuard {
  let currentKey: string | null = null
  let started = 0
  let shown = 0
  return {
    start(key) {
      if (key !== currentKey) {
        currentKey = key
        shown = started
      }
      started += 1
      const read = started
      return () => {
        if (read <= shown) return false
        shown = read
        return true
      }
    }
  }
}
