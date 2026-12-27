// In-memory scrollback of one session, trimmed by bytes: the stream is not decoded here, so there are no lines.

/** The same constant as the settings default. */
export { DEFAULT_SCROLLBACK_RING_BYTES } from '../../shared/ipc'

/** A byte FIFO that holds at most `maxBytes`; the oldest chunk is cut part-way when only part of it must go. */
export class ScrollbackRing {
  private chunks: Buffer[] = []
  private totalBytes = 0
  private maxBytes: number

  constructor(maxBytes: number) {
    this.maxBytes = maxBytes
  }

  append(chunk: Buffer): void {
    if (chunk.length === 0) return
    this.chunks.push(chunk)
    this.totalBytes += chunk.length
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
    return new Uint8Array(Buffer.concat(this.chunks, this.totalBytes))
  }

  private evict(): void {
    while (this.totalBytes > this.maxBytes && this.chunks.length > 0) {
      const oldest = this.chunks[0]
      const overflow = this.totalBytes - this.maxBytes
      if (oldest.length <= overflow) {
        this.chunks.shift()
        this.totalBytes -= oldest.length
      } else {
        this.chunks[0] = oldest.subarray(overflow)
        this.totalBytes -= overflow
      }
    }
  }
}
