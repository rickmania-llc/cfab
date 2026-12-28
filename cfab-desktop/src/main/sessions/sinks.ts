// Per-session fan-out of pty output to the attached views. Interactive views flush at frame rate, tiles every
// 300 ms, and batching drops no bytes. Only interactive flushes feed backpressure, so a tile cannot pause the pty.

import type { WebContents } from 'electron'
import type { ReplayPiece, SessionDataPayload, SessionStatePayload, SessionViewRole } from '../../shared/ipc'

export type ViewCadence = 'frame' | 'throttled'

const FRAME_FLUSH_MS = 16
const FRAME_FLUSH_BYTES = 64 * 1024
/** For passive tiles. */
const THROTTLED_FLUSH_MS = 300
/** Big batches are split, so that one huge redraw does not stall the renderer while it deserializes. */
const MAX_MESSAGE_BYTES = 256 * 1024
/** A passive view with more than this queued is re-synced from scrollback; well above the ring's default size. */
const PASSIVE_DEGRADE_BYTES = 4 * 1024 * 1024

/** The transport, apart from the fan-out so that it can be swapped (for `MessageChannelMain`, say). */
export interface SinkBacking {
  emitData(webContents: WebContents, payload: SessionDataPayload): void
  emitState(webContents: WebContents, payload: SessionStatePayload): void
}

/** A destroyed window is skipped, so that it cannot break delivery to the others. */
export const webContentsSinkBacking: SinkBacking = {
  emitData(webContents, payload) {
    if (webContents.isDestroyed()) return
    webContents.send('session:data', payload)
  },
  emitState(webContents, payload) {
    if (webContents.isDestroyed()) return
    webContents.send('session:state', payload)
  }
}

interface AttachedView {
  webContents: WebContents
  role: SessionViewRole
  cadence: ViewCadence
  /** While true, chunks are queued and not sent, until the view has taken its replay. */
  replayPending: boolean
  /**
   * The ring at `attach()` or at the last re-sync; `pending` holds what came after it, so nothing is lost or
   * doubled. `undefined` without a `snapshotRing`.
   */
  replaySnapshot: ReplayPiece[] | undefined
  pending: Buffer[]
  pendingBytes: number
  timer: ReturnType<typeof setTimeout> | null
  /** Removed by `detach`: the window outlives the session, and the listener would keep its ring and record alive. */
  onWebContentsDestroyed: () => void
}

export interface SessionSinkManagerOptions {
  backing?: SinkBacking
  /** Called for interactive views only. */
  onInteractiveFlush?: (viewId: number, byteLength: number) => void
  /** Called on every removal, also when the webContents is destroyed. */
  onDetach?: (viewId: number) => void
  /** The session's scrollback, taken at attach so that replay and live output share one boundary. */
  snapshotRing?: () => ReplayPiece[]
  /** An interactive view was given all output so far, and its terminal answers what the agent asked in it. */
  onAnswered?: () => void
}

/** Views are keyed by `webContents.id`: a renderer may attach to many sessions, and a session to many renderers. */
export class SessionSinkManager {
  private readonly sessionId: string
  private readonly backing: SinkBacking
  private readonly onInteractiveFlush?: (viewId: number, byteLength: number) => void
  private readonly onDetach?: (viewId: number) => void
  private readonly snapshotRing?: () => ReplayPiece[]
  private readonly onAnswered?: () => void
  private readonly views = new Map<number, AttachedView>()

  constructor(sessionId: string, options: SessionSinkManagerOptions = {}) {
    this.sessionId = sessionId
    this.backing = options.backing ?? webContentsSinkBacking
    this.onInteractiveFlush = options.onInteractiveFlush
    this.onDetach = options.onDetach
    this.snapshotRing = options.snapshotRing
    this.onAnswered = options.onAnswered
  }

  /** Attaching the same view again does nothing: it keeps its first role, and a replay in flight is not reset. */
  attach(webContents: WebContents, role: SessionViewRole): void {
    if (this.views.has(webContents.id)) return
    const cadence: ViewCadence = role === 'interactive' ? 'frame' : 'throttled'
    const onWebContentsDestroyed = (): void => this.detach(webContents.id)
    this.views.set(webContents.id, {
      webContents,
      role,
      cadence,
      replayPending: true,
      replaySnapshot: this.snapshotRing?.(),
      pending: [],
      pendingBytes: 0,
      timer: null,
      onWebContentsDestroyed
    })
    webContents.once('destroyed', onWebContentsDestroyed)
  }

  detach(viewId: number): void {
    const view = this.views.get(viewId)
    if (!view) return
    if (view.timer) clearTimeout(view.timer)
    if (!view.webContents.isDestroyed()) {
      view.webContents.removeListener('destroyed', view.onWebContentsDestroyed)
    }
    this.views.delete(viewId)
    this.onDetach?.(viewId)
  }

  /** Goes through `detach`, so that timers are cleared and backpressure hears of each view. */
  detachAll(): void {
    for (const viewId of Array.from(this.views.keys())) this.detach(viewId)
  }

  hasView(viewId: number): boolean {
    return this.views.has(viewId)
  }

  getRole(viewId: number): SessionViewRole | undefined {
    return this.views.get(viewId)?.role
  }

  /**
   * Returns the replay snapshot, then sends what was queued since and goes live.
   * `undefined` if the view is not attached or has already taken its replay.
   */
  consumeReplay(viewId: number): ReplayPiece[] | undefined {
    const view = this.views.get(viewId)
    if (!view || !view.replayPending) return undefined
    view.replayPending = false
    const snapshot = view.replaySnapshot
    view.replaySnapshot = undefined
    this.flush(view)
    if (view.role === 'interactive') this.onAnswered?.()
    return snapshot ?? []
  }

  /** A view awaiting its replay only queues, without limit: `PASSIVE_DEGRADE_BYTES` does not apply to it. */
  broadcastData(chunk: Buffer): void {
    for (const view of this.views.values()) {
      view.pending.push(chunk)
      view.pendingBytes += chunk.length

      if (view.replayPending) continue

      if (view.role === 'passive' && view.pendingBytes > PASSIVE_DEGRADE_BYTES) {
        this.degradeAndResync(view)
        continue
      }

      if (view.role === 'interactive' && view.pendingBytes >= FRAME_FLUSH_BYTES) {
        this.flush(view)
      } else {
        this.scheduleFlush(view)
      }
    }
  }

  /** State changes are rare and are sent at once, also to a view awaiting replay. An end comes after the last output. */
  broadcastState(payload: SessionStatePayload): void {
    for (const view of this.views.values()) {
      if (payload.state === 'exited' && !view.replayPending) this.flush(view)
      this.backing.emitState(view.webContents, payload)
    }
  }

  private scheduleFlush(view: AttachedView): void {
    if (view.timer) return
    const delay = view.cadence === 'frame' ? FRAME_FLUSH_MS : THROTTLED_FLUSH_MS
    view.timer = setTimeout(() => this.flush(view), delay)
  }

  /** Merges in arrival order and drops nothing; splits only at the message cap. */
  private flush(view: AttachedView): void {
    if (view.timer) {
      clearTimeout(view.timer)
      view.timer = null
    }
    if (view.pending.length === 0) return

    const combined = Buffer.concat(view.pending, view.pendingBytes)
    view.pending = []
    view.pendingBytes = 0

    for (let offset = 0; offset < combined.length; offset += MAX_MESSAGE_BYTES) {
      const slice = combined.subarray(offset, offset + MAX_MESSAGE_BYTES)
      this.backing.emitData(view.webContents, { id: this.sessionId, chunk: new Uint8Array(slice) })
    }

    // Only interactive views count towards backpressure.
    if (view.role !== 'interactive') return
    this.onInteractiveFlush?.(view.webContents.id, combined.length)
    this.onAnswered?.()
  }

  /**
   * For a passive view that fell too far behind: drops its queue and snapshots the ring again. It gets nothing
   * live until it calls `getScrollback`, and it is not told so.
   */
  private degradeAndResync(view: AttachedView): void {
    if (view.timer) {
      clearTimeout(view.timer)
      view.timer = null
    }
    view.pending = []
    view.pendingBytes = 0
    view.replayPending = true
    // The ring already holds the chunk that overflowed, so this snapshot includes it.
    view.replaySnapshot = this.snapshotRing?.()
  }
}
