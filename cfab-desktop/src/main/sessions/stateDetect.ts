// The four-state tracker + tunable waiting-for-input heuristic (RD
// d6-session-core R5). Reads RAW output recency pre-fan-out -- fed the same
// chunk `SessionRegistry`'s single `onData` subscription already reads
// (R2), never anything derived from a view's own coalescing cadence, so
// detection never depends on how fast/slow any particular attached view
// happens to be draining its own sink.

import type { SessionState, SessionStateMeta, WaitingDetectionThresholds } from '../../shared/ipc'

/** Fine enough relative to the ~500ms default stall threshold to feel responsive without polling excessively. */
const DEFAULT_POLL_INTERVAL_MS = 150
const BELL_BYTE = 0x07

export interface SessionStateDetectorOptions {
  /** Live lookup (mirrors the rest of this feature's SettingsStore convention) -- a runtime SettingsStore change to the prompt-pattern set or stall threshold takes effect on the very next poll tick, no restart, no re-spawn (RD R5: "retunable via the SettingsStore override... confirm it takes effect"). */
  getThresholds: () => Promise<WaitingDetectionThresholds>
  onTransition: (state: SessionState, meta?: SessionStateMeta) => void
  pollIntervalMs?: number
}

/** Compiled-pattern cache keyed by the serialized pattern-source list -- avoids recompiling the same small regex set on every poll tick across every session sharing the same (typically default) SettingsStore value. */
const compiledPatternCache = new Map<string, RegExp[]>()

function compilePatterns(sources: readonly string[]): RegExp[] {
  // `JSON.stringify` (not `sources.join(sep)`) as the cache key: it is
  // collision-proof across arbitrary pattern content (`['a b']` and
  // `['a','b']` serialize differently) AND fully printable. An earlier
  // bare separator here left a raw NUL byte in this source, which made git
  // treat the whole module as a binary blob -- invisible to diff/blame/
  // merge (QC W-2).
  const key = JSON.stringify(sources)
  let compiled = compiledPatternCache.get(key)
  if (!compiled) {
    // A malformed prompt pattern pushed through a SettingsStore override
    // must degrade gracefully -- skip just that one invalid source rather
    // than letting `new RegExp` throw an unhandled rejection inside the
    // async poll tick and silently break state detection for the session.
    // The waiting heuristic is never a hard gate (RD R5), so dropping a bad
    // pattern is the correct failure mode (QC I-2).
    compiled = sources.flatMap((source) => {
      try {
        return [new RegExp(source, 'i')]
      } catch {
        return []
      }
    })
    compiledPatternCache.set(key, compiled)
  }
  return compiled
}

/** Best-effort strip of simple ANSI CSI sequences (cursor moves, color resets) before pattern-matching a line -- heuristic hygiene only, not a terminal emulator. */
export function stripAnsi(line: string): string {
  // eslint-disable-next-line no-control-regex
  return line.replace(/\x1b\[[0-9;]*[A-Za-z]/g, '')
}

/**
 * Per-session four-state machine: `running` / `waiting-for-input` /
 * `idle` / `exited` (RD R5). `recordChunk` feeds it raw pty bytes;
 * `markExited` is the one terminal transition. Internally polls on a
 * timer (rather than only re-evaluating on new output) because the
 * waiting/idle distinction is itself defined by the ABSENCE of output --
 * something that never triggers its own callback.
 */
export class SessionStateDetector {
  private readonly getThresholds: () => Promise<WaitingDetectionThresholds>
  private readonly onTransition: (state: SessionState, meta?: SessionStateMeta) => void
  private state: SessionState = 'running'
  private lastOutputAt = Date.now()
  /**
   * Armed when a chunk carries BEL, cleared by any later bell-less output --
   * the signal is "bell, then silence". A recency window measured from the
   * bell itself can never work here: the bell byte IS output, so by the time
   * the stall gate (>= idleMs since last output) opens, any window <= idleMs
   * since the bell has always just expired (found via e2e M-6).
   */
  private bellPending = false
  /** The last non-empty output line (ANSI-stripped, trimmed) -- matched against the prompt-pattern set. Match on the last NON-EMPTY line specifically so a trailing blank line / cursor-reset never masks the actual prompt (RD R5 Notes). */
  private lastNonEmptyLine = ''
  private timer: ReturnType<typeof setInterval> | null

  constructor(options: SessionStateDetectorOptions) {
    this.getThresholds = options.getThresholds
    this.onTransition = options.onTransition
    const pollIntervalMs = options.pollIntervalMs ?? DEFAULT_POLL_INTERVAL_MS
    this.timer = setInterval(() => {
      void this.reevaluate()
    }, pollIntervalMs)
  }

  /**
   * Feeds one raw `onData` chunk (RD R5: reads recency "pre-fan-out", the
   * same single read `SessionRegistry`/`scrollback.ts`/`sinks.ts` already
   * consume). Decodes a heuristic-only, best-effort UTF-8 text copy purely
   * to run the prompt-pattern regexes against -- this decoded copy is
   * NEVER shipped over `session:data` (R2's "bytes stay bytes" governs the
   * fan-out payload, which stays the original `Buffer`; this is a
   * side-channel peek for detection purposes only).
   */
  recordChunk(chunk: Buffer): void {
    if (this.state === 'exited') return
    this.lastOutputAt = Date.now()
    this.bellPending = chunk.includes(BELL_BYTE)

    const text = chunk.toString('utf8')
    for (const rawLine of text.split(/\r?\n/)) {
      const stripped = stripAnsi(rawLine).trim()
      if (stripped.length > 0) this.lastNonEmptyLine = stripped
    }

    void this.reevaluate()
  }

  /** The one terminal transition (RD R5) -- stops the poll timer; `exited` is final and is never re-evaluated afterward. */
  markExited(exitCode: number): void {
    if (this.state === 'exited') return
    this.stop()
    this.state = 'exited'
    this.onTransition('exited', { exitCode })
  }

  /** Stops the poll timer without forcing an `exited` transition -- for cleanup paths that don't want to claim the process exited. */
  stop(): void {
    if (this.timer) {
      clearInterval(this.timer)
      this.timer = null
    }
  }

  private async reevaluate(): Promise<void> {
    if (this.state === 'exited') return
    const thresholds = await this.getThresholds()
    // Re-check post-await: `markExited` may have fired while this call was
    // suspended on `getThresholds()` (e.g. the process exited mid-poll).
    // Cast defeats TS's (overly confident) narrowing of `this.state` across
    // the `await` -- a concurrent `markExited` call is exactly the case
    // this guard exists for.
    if ((this.state as SessionState) === 'exited') return

    const stalledMs = Date.now() - this.lastOutputAt
    if (stalledMs < thresholds.idleMs) {
      this.transitionTo('running')
      return
    }

    const patternMatched = compilePatterns(thresholds.promptPatterns).some((re) =>
      re.test(this.lastNonEmptyLine)
    )

    if (patternMatched || this.bellPending) {
      this.transitionTo('waiting-for-input', { promptExcerpt: this.lastNonEmptyLine })
    } else {
      this.transitionTo('idle')
    }
  }

  private transitionTo(next: SessionState, meta?: SessionStateMeta): void {
    if (this.state === 'exited' || next === this.state) return
    this.state = next
    this.onTransition(next, meta)
  }
}
