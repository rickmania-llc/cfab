import { EventEmitter } from 'node:events'
import type { WebContents } from 'electron'
import type { Link, LinkEvents } from '../../src/main/sessions/held/HelperConnection'
import type { SessionViewPayload } from '../../src/shared/ipc'
import { protocolFile, requestMessages } from './fixtures'

type Json = Record<string, unknown>

export interface Heard {
  type: string
  data: string
  message?: Json & { t: string }
}

export function rawFrame(type: string, payload: Buffer | string, length?: number): Buffer {
  const body = typeof payload === 'string' ? Buffer.from(payload, 'latin1') : payload
  const header = Buffer.alloc(5)
  header.write(type, 'latin1')
  header.writeUInt32BE(length ?? body.length, 1)
  return Buffer.concat([header, body])
}

/** A message as the stored conversation of protocol 1 has it, changed by *over*. */
export function spoken(name: string, over: Json = {}): Buffer {
  const lines = Object.values(protocolFile()).filter(Array.isArray).flat()
  const line = lines.find((each) => each.from === 'helper' && each.type === 'J' && (JSON.parse(each.payload) as Json).t === name)
  if (!line) throw new Error(`the stored conversation has no ${name}`)
  return rawFrame('J', JSON.stringify({ ...(JSON.parse(line.payload) as Json), ...over }))
}

/** The same for a message about requests. */
export function told(name: string, over: Json = {}): Buffer {
  const found = requestMessages().find((each) => each.from === 'helper' && each.message.t === name)
  if (!found) throw new Error(`there is no example of ${name}`)
  return rawFrame('J', JSON.stringify({ ...found.message, ...over }))
}

/** The helper's end of one connection. */
export class HelperSide implements Link {
  readonly writes: Buffer[] = []
  isPaused = false
  /** The app closed its end, in order or at once. */
  isClosed = false
  private readonly events: LinkEvents
  private waiting: Buffer[] = []
  private isOver = false

  constructor(events: LinkEvents) {
    this.events = events
  }

  write(data: Buffer): void {
    if (this.isClosed) throw new Error('written after the end')
    this.writes.push(Buffer.from(data))
  }

  end(): void {
    this.isClosed = true
  }

  destroy(): void {
    this.isClosed = true
  }

  pause(): void {
    this.isPaused = true
  }

  resume(): void {
    this.isPaused = false
    for (const chunk of this.waiting.splice(0)) this.send(chunk)
  }

  /** Like a socket, it keeps what a paused reader does not take. */
  send(chunk: Buffer): void {
    if (this.isOver) return
    if (this.isPaused) this.waiting.push(chunk)
    else this.events.data(chunk)
  }

  output(text: string | Buffer): void {
    this.send(rawFrame('O', text))
  }

  say(name: string, over: Json = {}): void {
    this.send(spoken(name, over))
  }

  tell(name: string, over: Json = {}): void {
    this.send(told(name, over))
  }

  /** The connection ends without a word. */
  breakOff(): void {
    this.isOver = true
    this.events.closed()
  }

  heard(from = 0): Heard[] {
    const all = Buffer.concat(this.writes.slice(from))
    const found: Heard[] = []
    for (let at = 0; at < all.length;) {
      const type = String.fromCharCode(all[at])
      const length = all.readUInt32BE(at + 1)
      const data = all.subarray(at + 5, at + 5 + length).toString('latin1')
      found.push({ type, data, ...(type === 'J' ? { message: JSON.parse(Buffer.from(data, 'latin1').toString('utf8')) as Heard['message'] } : {}) })
      at += 5 + length
    }
    return found
  }

  messages(name?: string): (Json & { t: string })[] {
    return this.heard().flatMap(({ message }) => (message && (!name || message.t === name) ? [message] : []))
  }

  frames(type: string): string[] {
    return this.heard().filter((each) => each.type === type).map((each) => each.data)
  }
}

export interface MadeUpHelperOptions {
  /** False: every connection ends before anything is said. */
  takes?: boolean
  /** What it answers to hello; null for nothing at all. */
  answer?: Buffer | null
}

/** The helper of one session, inside this process: it speaks from the stored conversation of protocol 1. */
export class MadeUpHelper {
  readonly sides: HelperSide[] = []
  takes: boolean
  answer: Buffer | null
  pid = 0

  constructor({ takes = true, answer = spoken('welcome') }: MadeUpHelperOptions = {}) {
    this.takes = takes
    this.answer = answer
  }

  connect(events: LinkEvents): HelperSide {
    const side = new HelperSide(events)
    this.sides.push(side)
    const { takes, answer } = this
    setImmediate(() => {
      if (!takes) side.breakOff()
      else if (answer && !side.isClosed) side.send(answer)
    })
    return side
  }

  get side(): HelperSide {
    const last = this.sides.at(-1)
    if (!last) throw new Error('nobody has connected')
    return last
  }
}

let nextWindow = 1

/** A window that keeps what it is sent. */
export class HandWindow extends EventEmitter {
  readonly id = nextWindow++
  readonly sent: { channel: string; payload: SessionViewPayload & { chunk?: Uint8Array } }[] = []
  private isGone = false

  isDestroyed(): boolean {
    return this.isGone
  }

  send(channel: string, payload: SessionViewPayload & { chunk?: Uint8Array }): void {
    if (this.isGone) throw new Error('Object has been destroyed')
    this.sent.push({ channel, payload })
  }

  destroy(): void {
    this.isGone = true
    this.emit('destroyed')
  }

  /** As the gate takes it. */
  get contents(): WebContents {
    return this as unknown as WebContents
  }

  told(what?: SessionViewPayload['what']): SessionViewPayload[] {
    return this.sent.filter(({ channel, payload }) => channel === 'session:view' && (!what || payload.what === what)).map(({ payload }) => payload)
  }

  pieces(): string[] {
    return this.sent.flatMap(({ payload: { chunk } }) => (chunk ? [Buffer.from(chunk).toString('latin1')] : []))
  }

  /** Output and messages in the order they came. */
  order(): string[] {
    return this.sent.map(({ payload }) => (payload.chunk ? Buffer.from(payload.chunk).toString('latin1') : [payload.what, payload.cols, payload.rows].filter((part) => part !== undefined).join(' ')))
  }
}
