// In-memory scrollback of one session, trimmed by bytes: the stream is not decoded here, so there are no lines.

import type { ReplayPiece } from '../../shared/ipc'

/** The same constant as the settings default. */
export { DEFAULT_SCROLLBACK_RING_BYTES } from '../../shared/ipc'

interface Chunk {
  bytes: Buffer
  cols: number
  rows: number
  isAnswered: boolean
}

/** A byte FIFO that holds at most `maxBytes`; the oldest chunk is cut part-way when only part of it must go. */
export class ScrollbackRing {
  private chunks: Chunk[] = []
  private totalBytes = 0
  private maxBytes: number

  constructor(maxBytes: number) {
    this.maxBytes = maxBytes
  }

  /** The size is that of the terminal the output was written for. */
  append(bytes: Buffer, cols = 0, rows = 0): void {
    if (bytes.length === 0) return
    this.chunks.push({ bytes, cols, rows, isAnswered: false })
    this.totalBytes += bytes.length
    this.evict()
  }

  /** Evicts at once if the new bound is smaller. */
  setMaxBytes(maxBytes: number): void {
    this.maxBytes = maxBytes
    this.evict()
  }

  /** The whole ring as one buffer, oldest first. */
  snapshot(): Uint8Array {
    if (this.chunks.length === 0) return new Uint8Array(0)
    return new Uint8Array(Buffer.concat(this.chunks.map(({ bytes }) => bytes), this.totalBytes))
  }

  /** The whole ring, oldest first, in one piece for each stretch of the same size. */
  pieces(): ReplayPiece[] {
    const stretches: Chunk[][] = []
    for (const chunk of this.chunks) {
      const last = stretches.at(-1)
      if (last && isAlike(last[0], chunk)) last.push(chunk)
      else stretches.push([chunk])
    }
    return stretches.map((chunks) => ({ ...chunks[0], bytes: new Uint8Array(Buffer.concat(chunks.map(({ bytes }) => bytes))) }))
  }

  markAnswered(): void {
    for (let index = this.chunks.length - 1; index >= 0 && !this.chunks[index].isAnswered; index -= 1) {
      this.chunks[index].isAnswered = true
    }
  }

  private evict(): void {
    while (this.totalBytes > this.maxBytes && this.chunks.length > 0) {
      const oldest = this.chunks[0]
      const overflow = this.totalBytes - this.maxBytes
      if (oldest.bytes.length <= overflow) {
        this.chunks.shift()
        this.totalBytes -= oldest.bytes.length
      } else {
        oldest.bytes = oldest.bytes.subarray(overflow)
        this.totalBytes -= overflow
      }
    }
  }
}

function isAlike(one: Chunk, other: Chunk): boolean {
  return one.cols === other.cols && one.rows === other.rows && one.isAnswered === other.isAnswered
}
