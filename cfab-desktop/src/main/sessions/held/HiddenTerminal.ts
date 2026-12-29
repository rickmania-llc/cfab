// The terminal a launcher runs in until its session is shown somewhere else.

/* eslint-disable no-control-regex */
import type { IPty } from 'node-pty'
import { plainLine } from '../../../shared/bots/botText'
import { DEFAULT_SCROLLBACK_RING_BYTES, type TerminalFacts } from '../../../shared/ipc'
import { ScrollbackRing } from '../scrollback'

const QUESTION = /\x1b\]1([012]);\?(?:\x07|\x1b\\)|\x1b\]7501;\?(?:\x07|\x1b\\)|\x1b\[(\?u|>0?q|>0?c|0?c)|\x1b\[\?(\d{1,9})\$p/g
const BEGUN_QUESTION = /\x1b(?:\[(?:[?>]\d{0,9}\$?|0)?|\](?:\d{1,4}(?:;\??\x1b?)?)?)?$/
const CONTROL = /\x1b\[[0-?]*[ -/]*[@-~]|\x1b[\]P_^X][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[ -/]*[0-~]/g
const COLOURS = { 0: 'foreground', 1: 'background', 2: 'cursor_colour' } as const

/** What the app says for its terminals, or nothing where it does not know. */
function answerTo(match: RegExpExecArray, facts: TerminalFacts | null): string {
  const [, colour, short, mode] = match
  if (!facts) return ''
  if (colour) return facts[COLOURS[colour as unknown as keyof typeof COLOURS]] ?? ''
  if (mode) return `\x1b[?${mode};${facts.modes?.includes(Number(mode)) ? 2 : 0}$y`
  if (short === '?u') return facts.keyboard ? '\x1b[?0u' : ''
  if (short?.endsWith('q')) return facts.version ?? ''
  if (short?.startsWith('>')) return facts.secondary ?? ''
  return short ? (facts.attributes ?? '') : ''
}

/** A terminal that is handed on: what it has shown so far, and how it ended if it did. */
export interface RunningTerminal {
  pty: IPty
  /** From here on the caller has to listen. */
  take(): { shown: Buffer; exitCode: number | null }
}

export class HiddenTerminal implements RunningTerminal {
  readonly pty: IPty
  exitCode: number | null = null
  onEnd: () => void = () => {}
  private readonly facts: () => TerminalFacts | null
  private readonly kept = new ScrollbackRing(DEFAULT_SCROLLBACK_RING_BYTES)
  private readonly stops: (() => void)[] = []
  private isKept = true
  private rest = ''

  constructor(pty: IPty, facts: () => TerminalFacts | null) {
    this.pty = pty
    this.facts = facts
    const data = (pty.onData as unknown as (reader: (chunk: Buffer) => void) => { dispose(): void })((chunk) => this.read(chunk))
    const end = pty.onExit(({ exitCode }) => {
      this.exitCode = exitCode
      this.onEnd()
    })
    this.stops.push(() => data.dispose(), () => end.dispose())
  }

  /** Its output still has to be read, or the launcher would wait for that. */
  forget(): void {
    this.isKept = false
    this.kept.setMaxBytes(0)
  }

  take(): { shown: Buffer; exitCode: number | null } {
    for (const stop of this.stops) stop()
    return { shown: Buffer.concat([this.kept.snapshot(), Buffer.from(this.rest, 'latin1')]), exitCode: this.exitCode }
  }

  /** The lines printed so far, without anything that steers a terminal. */
  lines(): string[] {
    const text = Buffer.from(this.kept.snapshot()).toString('utf8').replace(CONTROL, '')
    return text.split(/[\r\n]+/).map(plainLine).filter((line) => line !== '')
  }

  close(): void {
    if (this.exitCode === null) this.pty.kill()
  }

  /** Questions are taken out: shown again later, a view would answer them once more, as if somebody typed. */
  private read(chunk: Buffer): void {
    const text = this.rest + chunk.toString('latin1')
    const shown = text.replace(QUESTION, (...found) => {
      const answer = answerTo(found as unknown as RegExpExecArray, this.facts())
      if (answer) this.pty.write(answer)
      return ''
    })
    this.rest = BEGUN_QUESTION.exec(shown)?.[0] ?? ''
    if (this.isKept) this.kept.append(Buffer.from(shown.slice(0, shown.length - this.rest.length), 'latin1'))
  }
}
