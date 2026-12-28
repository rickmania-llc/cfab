// Sorts what the terminal component gives: keys and pastes, mouse movement, focus, and its answers to questions.
// The desktop's copy of the runtime's `typed.Reader`, without a key that leaves the session.

/* eslint-disable no-control-regex */
import { REPLIES, type ReplyKind } from '../../../shared/terminalFacts'
import { HELPER_ESCAPE_WAIT_MS, HELPER_QUESTION_WAIT_MS } from './limits'

const PASTE_START = '\x1b[200~'
const PASTE_END = '\x1b[201~'

const SEQUENCE =
  /\x1b\[M[\x20-\xff]{3}|\x1b\[(?!M)[0-?]*[ -/]*[@-~]|\x1bO[ -~]|\x1b[\]P_^X][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\x1b|\x1b[^[O\]P_^X\x1b]/sy
const BEGUN = /\x1b(?:\[(?:M[\x20-\xff]{0,2}|[0-?]*[ -/]*)?|O|[\]P_^X][^\x07\x1b]*\x1b?)?$/sy
const MOUSE = /^(?:\x1b\[<(\d{1,9});\d+;\d+[Mm]|\x1b\[(\d{1,9});\d+;\d+M|\x1b\[M(.)..)$/s
/** Sequences only a terminal sends by itself; no key looks like them. */
const ONLY_REPLY = /^(?:\x1b\[[?>=][0-?]*[ -/]*[@-~]|\x1b\[[0-?]*\$y|\x1b\[[468];\d+;\d+t|\x1b[\]P_^X].*)$/s

const MOVES = 32
const WHEEL = 64

export interface Typed {
  kind: 'key' | 'passive' | 'focus' | 'reply'
  data: Buffer
  /** What a reply answers. */
  answers?: string
}

interface Piece {
  kind: Typed['kind']
  text: string
  answers?: string
}

function matchAt(pattern: RegExp, text: string, position: number): string | null {
  pattern.lastIndex = position
  return pattern.exec(text)?.[0] ?? null
}

function isMovement(whole: string): boolean {
  const match = MOUSE.exec(whole)
  if (!match) return false
  const [, modern, decimal, oldest] = match
  const button = modern ? Number(modern) : (decimal ? Number(decimal) : oldest.charCodeAt(0)) - 32
  return (button & (MOVES | WHEEL)) !== 0
}

/** A sequence cut in two stays whole, and a lone Escape is held for a moment. */
export class TypedInput {
  /** The questions that wait for an answer. */
  readonly expected = new Set<string>()
  private held = ''
  private heldUntil: number | null = null
  private pasting = false

  deadline(): number | null {
    return this.heldUntil
  }

  feed(data: Buffer, now: number): Typed[] {
    const text = this.held + data.toString('latin1')
    this.held = ''
    this.heldUntil = null
    const found: Piece[] = []
    let position = 0
    while (position < text.length) {
      if (this.pasting) {
        position = this.paste(text, position, found)
        continue
      }
      const escape = text.indexOf('\x1b', position)
      if (escape !== position) {
        const end = escape < 0 ? text.length : escape
        add(found, { kind: 'key', text: text.slice(position, end) })
        position = end
        continue
      }
      const match = matchAt(SEQUENCE, text, position)
      if (match === null) {
        if (matchAt(BEGUN, text, position) !== null) {
          this.held = text.slice(position)
          this.heldUntil = now + (this.held.length <= 2 ? HELPER_ESCAPE_WAIT_MS : HELPER_QUESTION_WAIT_MS)
          break
        }
        add(found, { kind: 'key', text: text[position] })
        position += 1
        continue
      }
      // An Escape before another sequence is a key of its own.
      const whole = match === '\x1b\x1b' ? '\x1b' : match
      position += whole.length
      this.sequence(whole, found)
    }
    return found.map(toBytes)
  }

  /** What was held back and turned out to be a key. */
  tick(now: number): Typed[] {
    if (this.heldUntil === null || now < this.heldUntil) return []
    const { held } = this
    this.held = ''
    this.heldUntil = null
    return held.length > 2 && ']P_'.includes(held[1]) ? [] : [toBytes({ kind: 'key', text: held })]
  }

  /** Passes a paste on as it comes; only a possible beginning of its end is held. */
  private paste(text: string, position: number, found: Piece[]): number {
    const end = text.indexOf(PASTE_END, position)
    if (end >= 0) {
      this.pasting = false
      const stop = end + PASTE_END.length
      add(found, { kind: 'key', text: text.slice(position, stop) })
      return stop
    }
    let keep = PASTE_END.length - 1
    while (keep > 0 && !(text.length - keep >= position && text.endsWith(PASTE_END.slice(0, keep)))) keep -= 1
    add(found, { kind: 'key', text: text.slice(position, text.length - keep) })
    this.held = text.slice(text.length - keep)
    return text.length
  }

  private sequence(whole: string, found: Piece[]): void {
    if (whole === PASTE_START) {
      this.pasting = true
      add(found, { kind: 'key', text: whole })
    } else if (whole === '\x1b[I' || whole === '\x1b[O') {
      found.push({ kind: 'focus', text: whole })
    } else {
      const answers = [...this.expected].find((kind) => REPLIES[kind as ReplyKind]?.test(whole))
      if (answers) found.push({ kind: 'reply', text: whole, answers })
      else if (REPLIES.scheme.test(whole)) found.push({ kind: 'passive', text: whole })
      else if (ONLY_REPLY.test(whole)) return
      else if (isMovement(whole)) found.push({ kind: 'passive', text: whole })
      else add(found, { kind: 'key', text: whole })
    }
  }
}

function add(found: Piece[], piece: Piece): void {
  const last = found.at(-1)
  if (piece.text === '') return
  if (last?.kind === 'key' && piece.kind === 'key') last.text += piece.text
  else found.push(piece)
}

function toBytes({ kind, text, answers }: Piece): Typed {
  return { kind, data: Buffer.from(text, 'latin1'), ...(answers ? { answers } : {}) }
}
