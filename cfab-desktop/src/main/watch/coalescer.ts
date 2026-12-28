// Debounce and burst coalescing per topic: one write shows up quickly, and thousands of writes become a few events
// with a `count`. Topics are independent, so a busy one never delays another.

export interface CoalescedEmission {
  topic: string
  /** Number of `record()` calls folded into this emission (1 for an isolated write). */
  count: number
  /** How many of them no narrower topic was told of as well. */
  own: number
  /** Set past `burstThreshold`: subscribers should re-read current state, not replay the writes. */
  reread: boolean
}

export type CoalescedEmitHandler = (emission: CoalescedEmission) => void

export interface CoalescerOptions {
  /** A topic flushes after this much quiet. It counts against how fast a write shows on screen. */
  debounceMs?: number
  /** The longest a continuous burst can delay a flush, so the UI keeps updating during a re-index. */
  maxWaitMs?: number
  burstThreshold?: number
}

const DEFAULT_DEBOUNCE_MS = 150
const DEFAULT_MAX_WAIT_MS = 400
const DEFAULT_BURST_THRESHOLD = 20

interface TopicState {
  count: number
  own: number
  timer: ReturnType<typeof setTimeout>
  firstRecordAt: number
}

export class Coalescer {
  private readonly emit: CoalescedEmitHandler
  private readonly debounceMs: number
  private readonly maxWaitMs: number
  private readonly burstThreshold: number
  private readonly topics = new Map<string, TopicState>()
  private suppressed = false

  constructor(emit: CoalescedEmitHandler, options: CoalescerOptions = {}) {
    this.emit = emit
    this.debounceMs = options.debounceMs ?? DEFAULT_DEBOUNCE_MS
    this.maxWaitMs = options.maxWaitMs ?? DEFAULT_MAX_WAIT_MS
    this.burstThreshold = options.burstThreshold ?? DEFAULT_BURST_THRESHOLD
  }

  /** Does nothing while suppressed. */
  record(topic: string, isOwn = true): void {
    if (this.suppressed) return

    const now = Date.now()
    const existing = this.topics.get(topic)
    const firstRecordAt = existing?.firstRecordAt ?? now
    const count = (existing?.count ?? 0) + 1
    const own = (existing?.own ?? 0) + (isOwn ? 1 : 0)
    if (existing) clearTimeout(existing.timer)

    const remainingBeforeMaxWait = this.maxWaitMs - (now - firstRecordAt)
    const delay = Math.max(0, Math.min(this.debounceMs, remainingBeforeMaxWait))

    const timer = setTimeout(() => this.flush(topic), delay)
    this.topics.set(topic, { count, own, timer, firstRecordAt })
  }

  private flush(topic: string): void {
    const state = this.topics.get(topic)
    if (!state) return
    this.topics.delete(topic)
    clearTimeout(state.timer)
    this.emit({ topic, count: state.count, own: state.own, reread: state.count > this.burstThreshold })
  }

  /** Suppressing discards pending batches: the re-read after a branch switch supersedes them. */
  setSuppressed(suppressed: boolean): void {
    this.suppressed = suppressed
    if (suppressed) {
      for (const state of this.topics.values()) {
        clearTimeout(state.timer)
      }
      this.topics.clear()
    }
  }

  flushAll(): void {
    for (const topic of [...this.topics.keys()]) {
      this.flush(topic)
    }
  }
}
