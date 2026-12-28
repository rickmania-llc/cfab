// One connection to the helper of a session: it opens, says hello, and turns what comes into output and messages.

import { lstatSync } from 'node:fs'
import { createConnection } from 'node:net'
import { dirname } from 'node:path'
import type { Clock } from './clock'
import { WELCOME_WAIT_MS } from './limits'
import { privacyFault } from './places'
import { frame, FrameReader, message, type InputFrame, type Message } from './wire'

export interface Link {
  write(data: Buffer): void
  /** Sends what is still to be sent, and closes. */
  end(): void
  destroy(): void
  pause(): void
  resume(): void
}

export interface LinkEvents {
  data(chunk: Buffer): void
  /** Once, also when the connection could not be made. */
  closed(): void
}

export type Connect = (path: string, events: LinkEvents) => Link

export const connectToSocket: Connect = (path, events) => {
  const socket = createConnection({ path })
  socket.on('data', events.data)
  socket.on('error', () => socket.destroy())
  socket.on('close', events.closed)
  return {
    write: (data) => void socket.write(data),
    end: () => void socket.end(),
    destroy: () => void socket.destroy(),
    pause: () => void socket.pause(),
    resume: () => void socket.resume()
  }
}

/** Whether only this user can have made the socket and can reach it. Node cannot ask who is at the other end. */
export function isPrivateSocket(path: string, uid: number): boolean {
  try {
    const found = lstatSync(path)
    lstatSync(dirname(path))
    return found.isSocket() && found.uid === uid && (found.mode & 0o777) === 0o600 && privacyFault(dirname(path), uid) === null
  } catch {
    return false
  }
}

export interface ConnectionEvents {
  welcome(told: Message): void
  refused(told: Message): void
  told(told: Message): void
  output(data: Buffer): void
  /** The connection ended, and this app did not end it. */
  broken(): void
}

export class HelperConnection {
  private readonly link: Link
  private readonly events: ConnectionEvents
  private readonly reader = new FrameReader()
  private readonly stopWaiting: () => void
  private isOpen = false
  private isOver = false

  constructor(connect: Connect, path: string, opening: Buffer, clock: Clock, events: ConnectionEvents) {
    this.events = events
    this.link = connect(path, { data: (chunk) => this.receive(chunk), closed: () => this.breakOff() })
    this.link.write(opening)
    this.stopWaiting = clock.after(WELCOME_WAIT_MS, () => {
      if (!this.isOpen) this.breakOff()
    })
  }

  say(name: string, fields?: Record<string, unknown>): void {
    if (!this.isOver) this.link.write(message(name, fields))
  }

  give(type: InputFrame, data: Buffer): void {
    if (!this.isOver) this.link.write(frame(type, data))
  }

  pause(): void {
    this.link.pause()
  }

  resume(): void {
    this.link.resume()
  }

  /** Goes on purpose. Nothing that comes afterwards is heard. */
  leave(): void {
    if (this.isOver) return
    this.say('leave')
    this.finish()
    // A connection that is not read never ends.
    this.link.resume()
    this.link.end()
  }

  private finish(): void {
    this.isOver = true
    this.stopWaiting()
  }

  private breakOff(): void {
    if (this.isOver) return
    this.finish()
    this.link.destroy()
    this.events.broken()
  }

  private receive(chunk: Buffer): void {
    if (this.isOver) return
    for (const found of this.reader.feed(chunk)) {
      if ('output' in found) {
        if (this.isOpen) this.events.output(found.output)
      } else {
        this.hear(found.message)
      }
      if (this.isOver) return
    }
    if (this.reader.broken) this.breakOff()
  }

  private hear(told: Message): void {
    if (this.isOpen) return this.events.told(told)
    if (told.t === 'welcome') {
      this.isOpen = true
      this.stopWaiting()
      this.events.welcome(told)
    } else if (told.t === 'refuse') {
      this.finish()
      this.link.destroy()
      this.events.refused(told)
    }
  }
}
