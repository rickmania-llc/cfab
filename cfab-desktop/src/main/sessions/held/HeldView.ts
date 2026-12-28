// One view of a held session: it joins, comes back after a break, and leaves. It knows nothing about other views.

import { CONNECTION_LOST, CONNECTION_NOT_PRIVATE, HELPER_STOPPED, endOfView, plainLine, refusedText } from '../../../shared/bots/botText'
import type { PixelSize, SessionViewPayload, SessionViewRole, TerminalFacts } from '../../../shared/ipc'
import { PASSED_ON } from '../../../shared/terminalFacts'
import type { Clock } from './clock'
import { HelperConnection, type Connect } from './HelperConnection'
import {
  CONNECT_AGAIN_AT_MS,
  CONNECTION_HOLDS_AFTER_MS,
  HELPER_FACTS_WAIT_MS,
  HELPER_MIN_PROTO,
  HELPER_PICTURE_WAIT_MS,
  HELPER_PIECE,
  HELPER_PROTO,
  HELPER_QUESTION_WAIT_MS
} from './limits'
import { TypedInput, type Typed } from './typedInput'
import { ViewStream } from './ViewStream'
import { message, sizeOf, type Message } from './wire'

export interface HeldViewDeps {
  id: string
  clock: Clock
  connect: Connect
  version: string
  /** The session's socket while its helper runs. */
  socket: () => string | null
  isPrivate: (socket: string) => boolean
  facts: () => TerminalFacts | null
  showBots: () => void
  send: (piece: Buffer) => void
  tell: (told: Omit<SessionViewPayload, 'id'>) => void
  /** The view has joined or left. */
  onJoined: () => void
  /** The helper has welcomed it. */
  onOpened: () => void
}

export interface ViewSize {
  cols: number
  rows: number
  px: PixelSize
}

/** A watching view shows the session at any size, so what it says here means nothing. */
const SIZE_OF_WATCHING: ViewSize = { cols: 80, rows: 24, px: [0, 0] }

export class HeldView {
  private readonly deps: HeldViewDeps
  private readonly drives: boolean
  private readonly stream: ViewStream
  private size: ViewSize
  private isFocused = false
  private isWanted = false
  /** The agent is gone, or the helper refused: another try could only say the same. */
  private isFinal = false
  private isOpen = false
  private connection: HelperConnection | null = null
  private typed = new TypedInput()
  /** Set while keys go nowhere, because nobody saw what they would answer. */
  private closed: { pictures: number | null; askAt: number } | null = null
  private readonly questions = new Map<string, () => void>()
  private stopWait: (() => void) | null = null
  private stopTick: (() => void) | null = null
  private openedAt = 0
  private brokenAt = 0
  private tries = 0

  constructor(deps: HeldViewDeps, role: SessionViewRole, size: ViewSize = SIZE_OF_WATCHING) {
    this.deps = deps
    this.drives = role === 'interactive'
    this.size = this.drives ? size : SIZE_OF_WATCHING
    this.stream = new ViewStream({
      role,
      clock: deps.clock,
      send: deps.send,
      onSlow: (isSlow) => (isSlow ? this.connection?.pause() : this.connection?.resume())
    })
  }

  get isJoined(): boolean {
    return this.connection !== null
  }

  join(): void {
    if (this.isWanted || this.isFinal) return
    this.isWanted = true
    this.tries = 0
    if (!this.drives || this.deps.facts()) return this.connect()
    this.stopWait = this.deps.clock.after(HELPER_FACTS_WAIT_MS, () => this.connect())
  }

  leave(): void {
    if (!this.isWanted) return
    this.isWanted = false
    this.stopWait?.()
    this.stopWait = null
    this.connection?.leave()
    this.letGo()
  }

  write(text: string): void {
    if (!this.drives || !this.isOpen) return
    if (this.closed) return this.askForPicture()
    this.sort(this.typed.feed(Buffer.from(text, 'utf8'), this.deps.clock.now()))
  }

  resize(size: ViewSize): void {
    if (!this.drives) return
    const isSame = size.cols === this.size.cols && size.rows === this.size.rows
    this.size = size
    if (!isSame) this.connection?.say('size', { ...size })
  }

  focus(isFocused: boolean): void {
    if (!this.drives || this.isFocused === isFocused) return
    this.isFocused = isFocused
    if (this.isOpen) this.sayFocus()
  }

  takeControl(): void {
    if (this.drives && this.isOpen) this.connection?.say('take_control')
  }

  factsChanged(): void {
    if (!this.isWanted) return
    if (this.connection) this.connection.say('facts', { facts: this.deps.facts(), complete: true })
    else if (this.tries === 0) this.connect()
  }

  drawn(bytes: number): void {
    this.stream.drawn(bytes)
  }

  private connect(): void {
    this.stopWait?.()
    this.stopWait = null
    const socket = this.deps.socket()
    if (socket === null) return this.finish('ended', HELPER_STOPPED)
    if (!this.deps.isPrivate(socket)) return this.finish('lost', CONNECTION_NOT_PRIVATE)
    this.typed = new TypedInput()
    this.connection = new HelperConnection(this.deps.connect, socket, this.hello(), this.deps.clock, {
      welcome: (told) => this.opened(told),
      refused: (told) => this.finish('refused', refusedText(this.deps.id, told.message)),
      told: (told) => this.told(told),
      output: (data) => this.output(data),
      broken: () => this.broken()
    })
    this.deps.onJoined()
  }

  private hello(): Buffer {
    const facts = this.deps.facts()
    const hello = message('hello', {
      proto: HELPER_PROTO, min_proto: HELPER_MIN_PROTO, client: 'desktop', version: this.deps.version,
      role: this.drives ? 'drive' : 'watch', ...this.size, history: this.drives, any_size: !this.drives,
      facts: this.drives ? {} : (facts ?? {})
    })
    return this.drives && facts ? Buffer.concat([hello, message('facts', { facts, complete: true })]) : hello
  }

  private opened(told: Message): void {
    this.isOpen = true
    this.openedAt = this.deps.clock.now()
    this.tell({ what: 'opening', ...sizeOf(told) })
    // A helper takes a new window for one the user looks at.
    if (this.drives) this.sayFocus()
    this.deps.onOpened()
  }

  private sayFocus(): void {
    this.connection?.say('focus', { focus: this.isFocused })
    // The wheel counts only from the window in control, also before anything was typed there.
    // In a view that is too small it would change the size of the session, which only the button may do.
    if (this.isFocused && !this.closed) this.connection?.say('take_control')
  }

  private closeKeys(pictures: number | null): void {
    this.closed = { pictures, askAt: this.deps.clock.now() + HELPER_PICTURE_WAIT_MS }
    this.typed = new TypedInput()
    this.stopTick?.()
    this.stopTick = null
  }

  /** The first output after a view fits again is only the settings; the picture comes with the second. */
  private output(data: Buffer): void {
    this.stream.add(data)
    if (this.closed?.pictures === null || !this.closed) return
    this.closed.pictures += 1
    if (this.closed.pictures > 1) this.closed = null
  }

  private askForPicture(): void {
    const now = this.deps.clock.now()
    if (!this.closed || this.closed.pictures === null || now < this.closed.askAt) return
    this.closed.askAt = now + HELPER_PICTURE_WAIT_MS
    this.connection?.say('resume')
  }

  private told(told: Message): void {
    switch (told.t) {
      case 'size': {
        const size = sizeOf(told)
        if (size) this.tell({ what: 'size', ...size })
        break
      }
      case 'ask':
        this.ask(told)
        break
      case 'suspend':
        // A view has no shell to go back to.
        if (this.drives) this.connection?.say('resume')
        break
      case 'open_list':
        if (this.drives) this.deps.showBots()
        break
      case 'notice':
        this.tell({ what: 'notice', text: plainLine(told.text) })
        break
      case 'parked':
        this.closeKeys(null)
        this.tell({ what: 'parked', ...sizeOf(told) })
        break
      case 'unparked':
        this.closeKeys(0)
        this.tell({ what: 'unparked' })
        break
      case 'exit':
        this.finish('ended', endOfView({
          how: told.how === 'unexpected' ? 'unexpected' : 'ended',
          code: typeof told.code === 'number' ? told.code : null,
          signal: typeof told.signal === 'string' ? told.signal : null
        }))
    }
  }

  private ask({ kind, text }: Message): void {
    if (!this.drives || typeof kind !== 'string' || typeof text !== 'string' || !PASSED_ON.has(kind)) return
    this.typed.expected.add(kind)
    this.questions.get(kind)?.()
    this.questions.set(kind, this.deps.clock.after(HELPER_QUESTION_WAIT_MS, () => this.settle(kind)))
    this.stream.add(Buffer.from(text, 'latin1'))
  }

  private settle(kind: string): void {
    this.questions.get(kind)?.()
    this.questions.delete(kind)
    this.typed.expected.delete(kind)
  }

  private sort(found: Typed[]): void {
    for (const { kind, data, answers } of found) {
      if (kind === 'passive') {
        this.connection?.give('P', data)
      } else if (kind === 'reply' && answers) {
        this.settle(answers)
        this.connection?.give('A', data)
      } else if (kind === 'key') {
        for (let at = 0; at < data.length; at += HELPER_PIECE) this.connection?.give('K', data.subarray(at, at + HELPER_PIECE))
      }
    }
    this.stopTick?.()
    this.stopTick = null
    const deadline = this.typed.deadline()
    if (deadline === null) return
    this.stopTick = this.deps.clock.after(deadline - this.deps.clock.now(), () => this.sort(this.typed.tick(this.deps.clock.now())))
  }

  private broken(): void {
    const now = this.deps.clock.now()
    if (this.tries === 0 || (this.isOpen && now - this.openedAt >= CONNECTION_HOLDS_AFTER_MS)) {
      this.tries = 0
      this.brokenAt = now
    }
    this.stream.flush()
    this.letGo()
    if (this.deps.socket() === null) return this.finish('ended', HELPER_STOPPED)
    const at = CONNECT_AGAIN_AT_MS[this.tries]
    if (at === undefined) return this.finish('lost', CONNECTION_LOST)
    this.tries += 1
    this.stopWait = this.deps.clock.after(Math.max(0, this.brokenAt + at - now), () => this.connect())
  }

  /** Nothing more is tried by itself. */
  private finish(what: 'ended' | 'lost' | 'refused', text?: string): void {
    this.tell({ what, text })
    this.isFinal = what !== 'lost'
    this.isWanted = false
    this.connection?.leave()
    this.letGo()
  }

  private tell(told: Omit<SessionViewPayload, 'id'>): void {
    this.stream.flush()
    this.deps.tell(told)
  }

  private letGo(): void {
    const wasJoined = this.connection !== null
    this.connection = null
    this.isOpen = false
    this.closed = null
    this.stopTick?.()
    this.stopTick = null
    for (const kind of [...this.questions.keys()]) this.settle(kind)
    this.stream.stop()
    if (wasJoined) this.deps.onJoined()
  }
}
