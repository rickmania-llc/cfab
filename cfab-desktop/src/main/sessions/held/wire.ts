// The messages between this app and a session's helper, as the runtime's README fixes them for protocol 1.

import { HELPER_LARGEST_FRAME, HELPER_LARGEST_SIDE } from './limits'

const HEADER = 5
const KNOWN_FRAMES = 'JOKPA'

export type InputFrame = 'K' | 'P' | 'A'
export type Message = Record<string, unknown> & { t: string }
export type FromHelper = { output: Buffer } | { message: Message }

export function frame(type: 'J' | InputFrame, payload: Buffer): Buffer {
  const header = Buffer.alloc(HEADER)
  header.write(type, 0, 'latin1')
  header.writeUInt32BE(payload.length, 1)
  return Buffer.concat([header, payload])
}

export function message(name: string, fields: Record<string, unknown> = {}): Buffer {
  return frame('J', Buffer.from(JSON.stringify({ t: name, ...fields }), 'utf8'))
}

function parse(payload: Buffer): Message | null {
  try {
    const found: unknown = JSON.parse(payload.toString('utf8'))
    return typeof found === 'object' && found !== null && typeof (found as Message).t === 'string' ? (found as Message) : null
  } catch {
    return null
  }
}

function isSide(value: unknown): value is number {
  return Number.isInteger(value) && (value as number) > 0 && (value as number) <= HELPER_LARGEST_SIDE
}

export function isSize(cols: unknown, rows: unknown): boolean {
  return isSide(cols) && isSide(rows)
}

/** The columns and rows a message names, when they are a terminal's size. */
export function sizeOf({ cols, rows }: Message): { cols: number; rows: number } | null {
  return isSide(cols) && isSide(rows) ? { cols, rows } : null
}

/** Turns bytes into output and messages, however they were cut. What it does not know it passes over. */
export class FrameReader {
  /** A length came that nobody may send: from here on nothing can be read. */
  broken = false
  private held: Buffer = Buffer.alloc(0)
  private skip = 0

  feed(data: Buffer): FromHelper[] {
    if (this.broken) return []
    const found: FromHelper[] = []
    let rest = this.held.length > 0 ? Buffer.concat([this.held, data]) : data
    for (;;) {
      const skipped = Math.min(this.skip, rest.length)
      this.skip -= skipped
      rest = rest.subarray(skipped)
      if (rest.length < HEADER) break
      const type = String.fromCharCode(rest[0])
      const length = rest.readUInt32BE(1)
      if (length > HELPER_LARGEST_FRAME) {
        this.broken = true
        break
      }
      if (!KNOWN_FRAMES.includes(type)) {
        this.skip = length
        rest = rest.subarray(HEADER)
        continue
      }
      if (rest.length < HEADER + length) break
      const payload = rest.subarray(HEADER, HEADER + length)
      rest = rest.subarray(HEADER + length)
      if (type === 'O') found.push({ output: payload })
      const told = type === 'J' ? parse(payload) : null
      if (told) found.push({ message: told })
    }
    this.held = Buffer.from(rest)
    return found
  }
}
