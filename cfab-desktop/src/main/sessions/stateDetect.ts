// Works from how recently the raw pty output arrived, read before it fans out to views, so a slow view never
// affects detection.

import { StringDecoder } from 'node:string_decoder'
import type { SessionState, SessionStateMeta, WaitingDetectionThresholds } from '../../shared/ipc'
import { TYPING_ECHO_MS } from '../../shared/sessionLimits'
import { TypedInput } from './held/typedInput'

/** Small against the default stall threshold, without polling hard. */
const DEFAULT_POLL_INTERVAL_MS = 150
const BELL_BYTE = 0x07

/* eslint-disable no-control-regex */
const CONTROL = /\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[PX^_][^\x1b]*\x1b\\|\x1b[ -/]*[0-~]/g
const BEGUN = /\x1b(?:\[[0-?]*[ -/]*|\][^\x07\x1b]*\x1b?|[PX^_][^\x1b]*\x1b?|[ -/]*)$/
/** A message for the user. The same number with a 4 is the progress of a command. */
const MESSAGE = /^\x1b\]9;(?!4;)/
/* eslint-enable no-control-regex */
const KEPT_OF_BEGUN = 64
/** Enter, Ctrl+C, Ctrl+D or Ctrl+Z, also as the end of a paste: the shell has it now, and what follows is its answer. */
// eslint-disable-next-line no-control-regex
const SENT = /[\r\n\x03\x04\x1a](?:\x1b\[201~)?$/
/** What the terminal says when a program asks whether it works. */
const STATUS_ANSWER = '\x1b[0n'

export interface SessionStateDetectorOptions {
  isShell?: boolean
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

/** The output of a shell in plain words. The bell byte also ends a title, which most prompts set: that calls nobody. */
class ShellOutput {
  private readonly decoder = new StringDecoder('utf8')
  private begun = ''

  read(chunk: Buffer): { text: string; isCall: boolean } {
    const all = this.begun + this.decoder.write(chunk)
    const end = BEGUN.exec(all)?.index ?? all.length
    const begun = all.slice(end)
    // How it begins is enough to know it by: a picture or a copied text can be long.
    this.begun = begun.length > KEPT_OF_BEGUN ? begun.slice(0, KEPT_OF_BEGUN) + (begun.endsWith('\x1b') ? '\x1b' : '') : begun
    let isCall = false
    const words = all.slice(0, end).replace(CONTROL, (sequence) => {
      isCall ||= MESSAGE.test(sequence)
      return ''
    })
    return { text: words.replaceAll('\x07', ''), isCall: isCall || words.includes('\x07') }
  }
}

/** What the user has begun to type into a shell and not sent yet. */
class ShellTyping {
  private readonly input = new TypedInput()
  private unfinishedAt: number | null = null

  /** Nothing here sees the questions of the shell's programs, so an answer about the cursor is always one. */
  constructor() {
    this.input.expected.add('cursor')
  }

  add(data: string, now: number): void {
    if (data === STATUS_ANSWER) return
    const found = this.input.feed(Buffer.from(data), now)
    // A lone Escape is held back in case more follows; the component gives sequences whole, so it is a key already.
    found.push(...this.input.tick(this.input.deadline() ?? 0))
    const last = found.findLast(({ kind }) => kind === 'key')
    if (last) this.unfinishedAt = SENT.test(last.data.toString('latin1')) ? null : now
  }

  isEchoAt(now: number): boolean {
    return this.unfinishedAt !== null && now - this.unfinishedAt <= TYPING_ECHO_MS
  }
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
  /** Null for an agent: one that sets its title and is silent has mostly stopped for the user. */
  private readonly shell: ShellOutput | null
  private readonly typing: ShellTyping | null

  constructor(options: SessionStateDetectorOptions) {
    this.getThresholds = options.getThresholds
    this.onTransition = options.onTransition
    this.shell = options.isShell ? new ShellOutput() : null
    this.typing = options.isShell ? new ShellTyping() : null
    const pollIntervalMs = options.pollIntervalMs ?? DEFAULT_POLL_INTERVAL_MS
    this.timer = setInterval(() => {
      void this.reevaluate()
    }, pollIntervalMs)
  }

  /** The text decoded here is only for matching prompts; views still get the raw bytes. */
  recordChunk(chunk: Buffer): void {
    if (this.state === 'exited') return
    this.lastOutputAt = Date.now()
    const { text, isCall } = this.shell?.read(chunk) ?? { text: chunk.toString('utf8'), isCall: chunk.includes(BELL_BYTE) }
    this.bellPending = isCall

    for (const rawLine of text.split(/\r?\n/)) {
      const stripped = stripAnsi(rawLine).trim()
      if (stripped.length > 0) this.lastNonEmptyLine = stripped
    }
    if (this.typing?.isEchoAt(this.lastOutputAt)) {
      this.bellPending = false
      this.lastNonEmptyLine = ''
    }

    void this.reevaluate()
  }

  /** Changes nothing for an agent. */
  typed(data: string): void {
    if (this.state !== 'exited') this.typing?.add(data, Date.now())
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
