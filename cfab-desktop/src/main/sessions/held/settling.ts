// Asks `cfab sessions` to settle records, one call at a time.

import type { Clock } from './clock'
import { SETTLE_EVERY_MS } from './limits'

export class SettlingRunner {
  private readonly run: () => Promise<unknown>
  private readonly clock: Clock
  private lastBegin = -Infinity
  private running = false
  private wanted = false
  private stopWaiting: (() => void) | null = null

  constructor(run: () => Promise<unknown>, clock: Clock) {
    this.run = run
    this.clock = clock
  }

  /** A reason that comes too early is kept for the next call. */
  ask(): void {
    this.wanted = true
    if (this.running || this.stopWaiting) return
    const wait = this.lastBegin + SETTLE_EVERY_MS - this.clock.now()
    if (wait <= 0) {
      void this.begin()
      return
    }
    this.stopWaiting = this.clock.after(wait, () => {
      this.stopWaiting = null
      void this.begin()
    })
  }

  stop(): void {
    this.stopWaiting?.()
    this.stopWaiting = null
    this.wanted = false
  }

  private async begin(): Promise<void> {
    this.wanted = false
    this.running = true
    this.lastBegin = this.clock.now()
    try {
      await this.run()
    } catch {
      // What it would have changed is tried again at the next reason.
    }
    this.running = false
    if (this.wanted) this.ask()
  }
}
