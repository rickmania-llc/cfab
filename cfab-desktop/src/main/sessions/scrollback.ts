// The per-session bounded in-memory byte ring (RD d6-session-core R2 ring
// portion; R10 ring sizing/eviction). Scrollback v1 is in-memory only --
// no disk persistence (R10); a `getScrollback` replay-on-attach snapshot is
// the ring's whole job (R2), fed to the sink manager's replay-then-live
// delivery (`sinks.ts`, step 4).
//
// Byte-based eviction, deliberately never line-based: the stream is binary
// (`Buffer`/`Uint8Array`), and line boundaries are a decode-time concept
// this engine does not own (R2's "bytes stay bytes" -- the renderer's
// stateful xterm decode is the only place a "line" exists).

/** RD Resolved & Carried Decisions §6: 1 MiB (1,048,576 bytes) per session -- re-exported from `src/shared/ipc.ts`'s single-sourced constant so this module's default matches the SettingsStore default without a second hard-coded literal. */
export { DEFAULT_SCROLLBACK_RING_BYTES } from '../../shared/ipc'

/**
 * A bounded FIFO byte ring: `append` grows it, `evict` trims from the
 * front (oldest first) once `maxBytes` is exceeded. Never trims from a
 * whole-chunk-only granularity -- the oldest chunk is partially sliced when
 * only part of it needs to go, so the ring's actual byte count never
 * overshoots `maxBytes` by more than the last chunk appended (RD R10's
 * "oldest bytes evict byte-wise on overrun").
 */
export class ScrollbackRing {
  private chunks: Buffer[] = []
  private totalBytes = 0
  private maxBytes: number

  constructor(maxBytes: number) {
    this.maxBytes = maxBytes
  }

  /** Appends one `onData` chunk (R2's single-reader fan-out feeds this on every chunk) and evicts oldest bytes if the ring now overruns its bound. */
  append(chunk: Buffer): void {
    if (chunk.length === 0) return
    this.chunks.push(chunk)
    this.totalBytes += chunk.length
    this.evict()
  }

  /** Live-reconfigures the bound (RD R10: `scrollback-ring-size` is a SettingsStore value, so a runtime change should take effect without a restart) -- immediately evicts if the new bound is smaller than the current content. */
  setMaxBytes(maxBytes: number): void {
    this.maxBytes = maxBytes
    this.evict()
  }

  /** The ring's full current contents, oldest-first, as one contiguous buffer -- the replay-on-attach payload `sessions.getScrollback` returns (R2/R10). */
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
        // Byte-wise partial trim of the oldest chunk -- never evicts a
        // whole chunk when only its leading bytes need to go.
        this.chunks[0] = oldest.subarray(overflow)
        this.totalBytes -= overflow
      }
    }
  }
}
