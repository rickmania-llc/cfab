// Works from how recently the raw pty output arrived, read before it fans out to views, so a slow view never
// affects detection.

import type { SessionState, SessionStateMeta, WaitingDetectionThresholds } from '../../shared/ipc'

/** Small against the default stall threshold, without polling hard. */
const DEFAULT_POLL_INTERVAL_MS = 150
const BELL_BYTE = 0x07

export interface SessionStateDetectorOptions {
  /** Read on every tick, so a settings change applies to running sessions. */
  getThresholds: () => Promise<WaitingDetectionThresholds>
  onTransition: (state: SessionState, meta?: SessionStateMeta) => void
  pollIntervalMs?: number
}

const compiledPatternCache = new Map<string, RegExp[]>()

function compilePatterns(sources: readonly string[]): RegExp[] {
  // JSON, not a joined string: two different lists can never share a key.
  const key = JSON.stringify(sources)
  let compiled = compiledPatternCache.get(key)
  if (!compiled) {
    // A bad user pattern is skipped: a throw here would reject inside the poll and stop state detection.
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

/** Strips simple CSI sequences only: enough for matching a prompt, not a terminal emulator. */
export function stripAnsi(line: string): string {
  // eslint-disable-next-line no-control-regex
  return line.replace(/\x1b\[[0-9;]*[A-Za-z]/g, '')
}

/** Polls on a timer, because waiting and idle are defined by the absence of output. */
export class SessionStateDetector {
  private readonly getThresholds: () => Promise<WaitingDetectionThresholds>
  private readonly onTransition: (state: SessionState, meta?: SessionStateMeta) => void
  private state: SessionState = 'running'
  private lastOutputAt = Date.now()
  /**
   * The signal is "bell, then silence", so any later output without a bell clears this. A time window since the
   * bell cannot work: the bell byte is itself output, so the window has expired when the stall threshold is met.
   */
  private bellPending = false
  /** The last non-empty line, so a trailing blank line or cursor reset never hides the prompt. */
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

  /** The text decoded here is only for matching prompts; views still get the raw bytes. */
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

  markExited(exitCode: number): void {
    if (this.state === 'exited') return
    this.stop()
    this.state = 'exited'
    this.onTransition('exited', { exitCode })
  }

  /** Stops polling without claiming that the process exited. */
  stop(): void {
    if (this.timer) {
      clearInterval(this.timer)
      this.timer = null
    }
  }

  private async reevaluate(): Promise<void> {
    if (this.state === 'exited') return
    const thresholds = await this.getThresholds()
    // `markExited` may have run during the await; the cast undoes TypeScript's narrowing.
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
