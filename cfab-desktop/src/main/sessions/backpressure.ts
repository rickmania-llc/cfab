// Application-level, ACK-based flow control (RD d6-session-core R3; plan
// pin 8) -- interactive views govern, observers never gate. `webContents.
// send`/MessagePort give no OS-level backpressure, so the renderer's own
// `write(chunk, cb)` callback accumulates processed chars and acks every
// >= `CharCountAckSize`; main tracks `unacked = sent - acked` PER
// INTERACTIVE VIEW and calls `pty.pause()`/`pty.resume()` at the VS Code
// watermarks (real OS-pty socket backpressure).
//
// The hard invariant `CharCountAckSize <= LowWatermarkChars` is asserted at
// construction (a correctness trap per the RD's own Notes, not a tuning
// knob) -- never just documented and hoped for.

import { CHAR_COUNT_ACK_SIZE, HIGH_WATERMARK_CHARS, LOW_WATERMARK_CHARS } from '../../shared/ipc'

export interface BackpressureCallbacks {
  onPause: () => void
  onResume: () => void
}

/**
 * Tracks `unacked` bytes-sent-minus-chars-acked PER interactive viewId for
 * one session, and calls `onPause`/`onResume` at the VS Code watermarks.
 * Deliberately never fed a passive view's sent/ack counts -- "observers
 * never gate" (RD R3) is enforced by the *caller* (`SessionRegistry`/
 * `sinks.ts`) simply never calling `recordSent`/`recordAck` for a passive
 * view, not by a role check inside this class. With zero interactive
 * views tracked, `maxUnacked` is 0 (below every watermark), so "no
 * interactive view attached -> never pause" holds by construction.
 *
 * Unit note: main never decodes PTY output (R2's "bytes stay bytes"), so
 * `recordSent`'s count is the raw byte length flushed to that view, used
 * as this ledger's proxy for the VS Code constants' "chars sent" side --
 * the renderer's own ack count is whatever it computes from its decode.
 * Both watermarks and the ack granularity are nominal units of the same
 * ledger, so the pause/resume behavior holds regardless of an exact
 * byte-vs-UTF16-char equivalence.
 */
export class InteractiveBackpressureTracker {
  private readonly callbacks: BackpressureCallbacks
  private readonly unackedByView = new Map<number, number>()
  private paused = false

  constructor(callbacks: BackpressureCallbacks) {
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

  /** Records bytes flushed to an interactive view. Never call this for a passive view -- that is precisely how "observers never gate" would be violated. */
  recordSent(viewId: number, byteLength: number): void {
    const next = (this.unackedByView.get(viewId) ?? 0) + byteLength
    this.unackedByView.set(viewId, next)
    this.evaluate()
  }

  /** Records an interactive view's `session:ack(id, n)` (RD R3). */
  recordAck(viewId: number, n: number): void {
    if (!this.unackedByView.has(viewId)) return
    const current = this.unackedByView.get(viewId) ?? 0
    this.unackedByView.set(viewId, Math.max(0, current - n))
    this.evaluate()
  }

  /** Stops tracking a detached/demoted interactive view -- its contribution to `maxUnacked` disappears, which can itself trigger a resume (a session with multiple interactive views pauses when ANY crosses the high watermark; removing the one holding it there can release the pty). */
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
