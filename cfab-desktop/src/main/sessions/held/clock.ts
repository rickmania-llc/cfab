// Time as the session code sees it, so that a check can move it.

export interface Clock {
  now(): number
  /** Calls *act* once after *ms*; the answer takes the call back. */
  after(ms: number, act: () => void): () => void
}

export const systemClock: Clock = {
  now: () => Date.now(),
  after: (ms, act) => {
    const timer = setTimeout(act, ms)
    return () => clearTimeout(timer)
  }
}
