// Debounce + burst-coalescing engine (RD d4-watcher-topics R2) -- implements
// the handoff §8 responsiveness contract: a single write becomes a visible
// update within the <500ms typical budget (debounce included), and a full
// re-index (thousands of writes) collapses into coalesced events carrying a
// `count`, signaling "re-read, don't replay" past a burst threshold (grail
// C8: ~140ms reads make a full re-read cheap).
//
// Pure timer bookkeeping -- no fs/electron import -- so it's exercised
// directly (fake timers) without chokidar or a real store. Per-topic state
// is fully independent: a burst on one project's subtree never stalls an
// unrelated topic's own debounce window (RD R2 Notes).

export interface CoalescedEmission {
  topic: string
  /** Number of `record()` calls folded into this emission (1 for an isolated write). */
  count: number
  /**
   * Past `burstThreshold`, instructs subscribers to re-read current state
   * rather than replay intermediates -- the same "on-disk file is the
   * truth" rule R9's dropped `seq`/`catch_up` and R7's resubscribe re-read
   * both rely on.
   */
  reread: boolean
}

export type CoalescedEmitHandler = (emission: CoalescedEmission) => void

export interface CoalescerOptions {
  /**
   * Debounce window (ms): a topic flushes after this much quiet. Tunable,
   * not a magic number (RD R2) -- deliberately well under the 500ms
   * end-to-end budget, which also covers IPC delivery + a ~140ms re-read
   * (grail C8).
   */
  debounceMs?: number
  /**
   * Hard ceiling (ms) on how long a *continuous* burst can defer its first
   * flush. Without this, a topic under constant churn (a full re-index)
   * would never go quiet long enough to flush at all -- `maxWaitMs` forces
   * a periodic flush so the UI stays responsive throughout the burst, not
   * just after it ends.
   */
  maxWaitMs?: number
  /** Coalesced-write count past which an emission's `reread` flips to `true`. */
  burstThreshold?: number
}

const DEFAULT_DEBOUNCE_MS = 150
const DEFAULT_MAX_WAIT_MS = 400
const DEFAULT_BURST_THRESHOLD = 20

interface TopicState {
  count: number
  timer: ReturnType<typeof setTimeout>
  firstRecordAt: number
}

/**
 * Wraps a classified event stream (WatcherService, R1) with per-topic
 * debounce + burst coalescing before any fan-out exists (R2), so the
 * subscription transport (R4) is built against an already-coalesced stream.
 */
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

  /**
   * Records one classified write on `topic`. Refreshes that topic's
   * debounce timer up to `maxWaitMs` since the first unflushed write on it,
   * then flushes a single coalesced emission. No-op while suppressed (R3:
   * the branch-switch window swallows incremental events in favor of a
   * single `store:reloaded`).
   */
  record(topic: string): void {
    if (this.suppressed) return

    const now = Date.now()
    const existing = this.topics.get(topic)
    const firstRecordAt = existing?.firstRecordAt ?? now
    const count = (existing?.count ?? 0) + 1
    if (existing) clearTimeout(existing.timer)

    const remainingBeforeMaxWait = this.maxWaitMs - (now - firstRecordAt)
    const delay = Math.max(0, Math.min(this.debounceMs, remainingBeforeMaxWait))

    const timer = setTimeout(() => this.flush(topic), delay)
    this.topics.set(topic, { count, timer, firstRecordAt })
  }

  private flush(topic: string): void {
    const state = this.topics.get(topic)
    if (!state) return
    this.topics.delete(topic)
    clearTimeout(state.timer)
    this.emit({ topic, count: state.count, reread: state.count > this.burstThreshold })
  }

  /**
   * R3: swallow incremental writes during a branch-switch suppression
   * window -- the switch fans exactly one `store:reloaded` instead. Any
   * mid-flight batches are discarded (never flushed once suppression
   * lifts) since the switch's clean re-read supersedes them.
   */
  setSuppressed(suppressed: boolean): void {
    this.suppressed = suppressed
    if (suppressed) {
      for (const state of this.topics.values()) {
        clearTimeout(state.timer)
      }
      this.topics.clear()
    }
  }

  /** Forces an immediate flush of every pending topic (shutdown/manual refresh). */
  flushAll(): void {
    for (const topic of [...this.topics.keys()]) {
      this.flush(topic)
    }
  }
}
