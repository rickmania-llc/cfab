// What one view gets: output in joined pieces, and messages about the view at their place between them.

import { HIGH_WATERMARK_CHARS, LOW_WATERMARK_CHARS, type SessionViewRole } from '../../../shared/ipc'
import type { Clock } from './clock'
import {
  TYPING_VIEW_FLUSH_BYTES,
  TYPING_VIEW_FLUSH_MS,
  WATCHING_VIEW_FLUSH_MS,
  WATCHING_VIEW_MOST_BYTES
} from './limits'

export interface ViewStreamDeps {
  role: SessionViewRole
  clock: Clock
  send: (piece: Buffer) => void
  /** The view is too far behind, or has caught up. */
  onSlow: (isSlow: boolean) => void
}

export class ViewStream {
  private readonly deps: ViewStreamDeps
  private readonly isWatching: boolean
  private gathered: Buffer[] = []
  private gatheredBytes = 0
  /** Sent, and not drawn yet. */
  private unread = 0
  private isSlow = false
  private stopTimer: (() => void) | null = null
  private sentAt = -Infinity

  constructor(deps: ViewStreamDeps) {
    this.deps = deps
    this.isWatching = deps.role === 'passive'
  }

  add(data: Buffer): void {
    if (data.length === 0) return
    this.gathered.push(data)
    this.gatheredBytes += data.length
    if (this.isWatching) {
      this.flushWhenDrawn()
    } else {
      while (this.gatheredBytes >= TYPING_VIEW_FLUSH_BYTES) this.sendFirst(TYPING_VIEW_FLUSH_BYTES)
      if (this.gatheredBytes > 0) this.flushAfter(TYPING_VIEW_FLUSH_MS)
    }
    this.weigh()
  }

  /** Sends what was gathered. Everything the view is told besides goes out after it. */
  flush(): void {
    this.stopTimer?.()
    this.stopTimer = null
    if (this.gatheredBytes > 0) this.sendFirst(this.gatheredBytes)
    this.weigh()
  }

  drawn(bytes: number): void {
    this.unread = Math.max(0, this.unread - bytes)
    if (this.isWatching && this.gatheredBytes > 0) this.flushWhenDrawn()
    this.weigh()
  }

  /** The next connection starts with nothing owed. */
  stop(): void {
    this.stopTimer?.()
    this.stopTimer = null
    this.gathered = []
    this.gatheredBytes = 0
    this.unread = 0
    this.isSlow = false
  }

  /** A watching view gets its next piece only after it drew the last one, and not more often than its pace. */
  private flushWhenDrawn(): void {
    if (this.unread === 0) this.flushAfter(Math.max(0, this.sentAt + WATCHING_VIEW_FLUSH_MS - this.deps.clock.now()))
  }

  private flushAfter(ms: number): void {
    this.stopTimer ??= this.deps.clock.after(ms, () => {
      this.stopTimer = null
      this.flush()
    })
  }

  private sendFirst(bytes: number): void {
    const all = Buffer.concat(this.gathered, this.gatheredBytes)
    const rest = all.subarray(bytes)
    this.gathered = rest.length > 0 ? [rest] : []
    this.gatheredBytes = rest.length
    this.unread += bytes
    this.sentAt = this.deps.clock.now()
    this.deps.send(all.subarray(0, bytes))
  }

  private weigh(): void {
    const waiting = this.isWatching ? this.unread + this.gatheredBytes : this.unread
    const [most, few] = this.isWatching
      ? [WATCHING_VIEW_MOST_BYTES, WATCHING_VIEW_MOST_BYTES / 2]
      : [HIGH_WATERMARK_CHARS, LOW_WATERMARK_CHARS]
    if (!this.isSlow && waiting >= most) this.turn(true)
    else if (this.isSlow && waiting <= few) this.turn(false)
  }

  private turn(isSlow: boolean): void {
    this.isSlow = isSlow
    this.deps.onSlow(isSlow)
  }
}
