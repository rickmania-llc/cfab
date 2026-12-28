// One clock for every text of a window that says how long something takes.
import { useSyncExternalStore } from 'react'

const TICK_MS = 1000

let now = Date.now()
let interval: ReturnType<typeof setInterval> | null = null
const listeners = new Set<() => void>()

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  if (!interval) {
    now = Date.now()
    interval = setInterval(() => {
      now = Date.now()
      for (const each of [...listeners]) each()
    }, TICK_MS)
  }
  return () => {
    listeners.delete(listener)
    if (listeners.size > 0 || !interval) return
    clearInterval(interval)
    interval = null
  }
}

/** Draws again only when the text itself is another one. */
export function useTicking(textAt: (now: number) => string): string {
  return useSyncExternalStore(subscribe, () => textAt(now))
}

/** A text that changes with time, so that only it is drawn again and not what is around it. */
export function Ticking({ text }: { text: (now: number) => string }) {
  return useTicking(text)
}
