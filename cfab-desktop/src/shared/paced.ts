/** Time as this needs it, so that a check can move it. */
export interface PaceClock {
  now(): number
  after(ms: number, act: () => void): () => void
}

/** Does *act* at once and then at most once in *ms*. What was asked in between is done at the end of it. */
export function paced(act: () => void, ms: number, clock: PaceClock): { ask: () => void; stop: () => void } {
  let last = -Infinity
  let takeBack: (() => void) | null = null
  const go = (): void => {
    takeBack = null
    last = clock.now()
    act()
  }
  return {
    ask: () => {
      if (takeBack) return
      const wait = last + ms - clock.now()
      if (wait > 0) takeBack = clock.after(wait, go)
      else go()
    },
    stop: () => {
      takeBack?.()
      takeBack = null
    }
  }
}
