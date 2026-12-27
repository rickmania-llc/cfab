// ACK-based flow control for one pty, since `webContents.send` gives no backpressure: the renderer acks what it
// has processed, and the pty is paused while any interactive view is too far behind.

import { CHAR_COUNT_ACK_SIZE, HIGH_WATERMARK_CHARS, LOW_WATERMARK_CHARS } from '../../shared/ipc'

export interface BackpressureCallbacks {
  onPause: () => void
  onResume: () => void
}

/**
 * The caller (`sinks.ts`) records interactive views only: a passive view never acks, so it would pause the pty.
 * Both sides count bytes, although the limits are named `_CHARS`.
 */
export class InteractiveBackpressureTracker {
  private readonly callbacks: BackpressureCallbacks
  private readonly unackedByView = new Map<number, number>()
  private paused = false

  constructor(callbacks: BackpressureCallbacks) {
    // A larger ack step could leave an unacked rest above the low mark, and the pty paused for good.
    if (CHAR_COUNT_ACK_SIZE > LOW_WATERMARK_CHARS) {
      throw new Error(
        `CharCountAckSize (${CHAR_COUNT_ACK_SIZE}) must be <= LowWatermarkChars (${LOW_WATERMARK_CHARS}) -- violating this invariant can wedge the pty permanently (RD R3).`
      )
    }
    this.callbacks = callbacks
  }

  get isPaused(): boolean {
    return this.paused
  }

  /** Never call this for a passive view: observers must not be able to pause the pty. */
  recordSent(viewId: number, byteLength: number): void {
    const next = (this.unackedByView.get(viewId) ?? 0) + byteLength
    this.unackedByView.set(viewId, next)
    this.evaluate()
  }

  recordAck(viewId: number, n: number): void {
    if (!this.unackedByView.has(viewId)) return
    const current = this.unackedByView.get(viewId) ?? 0
    this.unackedByView.set(viewId, Math.max(0, current - n))
    this.evaluate()
  }

  /** A removed view no longer counts, which may resume the pty. */
  detachView(viewId: number): void {
    this.unackedByView.delete(viewId)
    this.evaluate()
  }

  private evaluate(): void {
    let maxUnacked = 0
    for (const unacked of this.unackedByView.values()) {
      if (unacked > maxUnacked) maxUnacked = unacked
    }
    if (!this.paused && maxUnacked >= HIGH_WATERMARK_CHARS) {
      this.paused = true
      this.callbacks.onPause()
    } else if (this.paused && maxUnacked <= LOW_WATERMARK_CHARS) {
      this.paused = false
      this.callbacks.onResume()
    }
  }
}
