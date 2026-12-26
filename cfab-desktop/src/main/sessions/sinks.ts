// The abstracted per-view sink + `webContents.send` baseline delivery (RD
// d6-session-core R2 sink portion; R9 transport), plus role-based
// coalescing (R4). Fan-out logic only ever calls this module's own methods
// -- never a concrete `webContents.send` at a call site outside
// `SinkBacking` -- so the `MessageChannelMain` scale path (Resolved &
// Carried Decisions §7: "ship the baseline; decide the port path on
// measured IPC load") is a drop-in swap of `SinkBacking` later, never a
// fan-out rewrite.
//
// Step 4 landed attach/detach + the replay-then-live ordering + a bare,
// un-coalesced baseline. Step 5 (this revision) adds the role-based
// coalescing buffers on top of that same attach/detach/replay bookkeeping:
// interactive views flush every ~8-16ms/~16-64KB (frame cadence), throttled
// tiles every ~250-500ms (the ~2fps Command Center cadence -- produced
// HERE, upstream, never by an xterm setting), every outbound message is
// capped at ~256KB (split a larger coalesced batch across messages), and
// merge-adjacent NEVER drops a byte -- the only "loss" is the ring (R3/R10)
// evicting already-delivered scrollback for a session with no interactive
// reader, never a live-stream drop. A slow PASSIVE view that overflows its
// own backlog is marked back into replay-pending and re-synced by a fresh
// scrollback replay next time it calls `getScrollback` -- it is never
// gated/paused (that would violate "observers never gate", RD R3/R4); an
// INTERACTIVE view's flushed byte count feeds `InteractiveBackpressureTracker`
// (`backpressure.ts`) via `onInteractiveFlush` -- a passive view's flush
// never does, which is what keeps a slow tile from ever pausing the pty.

import type { WebContents } from 'electron'
import type { SessionDataPayload, SessionStatePayload, SessionViewRole } from '../../shared/ipc'

export type ViewCadence = 'frame' | 'throttled'

/** Interactive frame cadence (RD R4: ~8-16ms / ~16-64KB band) -- concrete defaults inside the band, per the RD's own Notes ("pick concrete defaults inside the bands... and keep them adjustable"). */
const FRAME_FLUSH_MS = 16
const FRAME_FLUSH_BYTES = 64 * 1024
/** Throttled/passive-tile cadence (RD R4: ~250-500ms band -- the ~2fps Command Center cadence). */
const THROTTLED_FLUSH_MS = 300
/** Per-message cap (RD R4) -- split a larger coalesced batch across messages so one huge redraw never stalls a renderer's structured-clone deserialize. */
const MAX_MESSAGE_BYTES = 256 * 1024
/**
 * Heuristic backlog cap before a PASSIVE view is marked degraded and
 * re-synced by a fresh scrollback replay rather than ever gating the pty
 * (RD R3: "a passive view that falls behind is re-synced by scrollback
 * replay, not by gating"). Deliberately generous relative to the ring's
 * own default size (1 MiB) -- a tile should only hit this after falling
 * meaningfully behind, not on ordinary coalescing jitter.
 */
const PASSIVE_DEGRADE_BYTES = 4 * 1024 * 1024

/**
 * The abstracted sink backing (RD R2: `{ emit(chunk), onAck(cb) }`) --
 * `SessionSinkManager` calls only this interface, never `webContents.send`
 * directly. `onAck` isn't modeled as a callback-registration function here
 * (acks arrive over the separate `session:ack` invoke channel wired in the
 * final step, not a per-view push) but the transport-abstraction intent is
 * the same: the *data emission* backing is swappable without touching
 * fan-out call sites, which is this interface's actual job.
 */
export interface SinkBacking {
  emitData(webContents: WebContents, payload: SessionDataPayload): void
  emitState(webContents: WebContents, payload: SessionStatePayload): void
}

/** RD R9 / Resolved & Carried Decisions §7 -- the v1 baseline backing, a thin `webContents.send` wrapper. A destroyed webContents is a silent no-op (mirrors `cliHandlers.ts`'s `broadcastCliProgress` defense) -- a closed window must never throw fan-out for every other attached view. */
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
  /** True from `attach()` until the caller consumes a `getScrollback()` replay snapshot for this view -- while true, incoming live chunks are queued but never flushed, so a late joiner's replay-then-live delivery never tears (RD R2). Also set back to `true` when a passive view's backlog is degraded-and-resynced (RD R3/R4). */
  replayPending: boolean
  /**
   * The ring snapshot frozen at this view's `attach()` (or last
   * degrade-and-resync) moment -- the exact replay payload
   * `SessionRegistry.getScrollback` hands this joiner (RD R2, QC W-1 fix).
   * Capturing the boundary HERE, not at `getScrollback()` time, is what
   * makes replay and the buffered-`pending` flush share one boundary: every
   * chunk up to attach is in this frozen snapshot, every chunk after attach
   * is in `pending`, so the joiner sees a single monotonic byte stream with
   * no duplicated region at the replay/live seam. `undefined` only when no
   * ring-snapshot source was wired (see `snapshotRing`), in which case the
   * registry falls back to a fresh ring snapshot. */
  replaySnapshot: Uint8Array | undefined
  pending: Buffer[]
  pendingBytes: number
  timer: ReturnType<typeof setTimeout> | null
  /**
   * This view's `webContents.once('destroyed')` cleanup, kept so `detach` can
   * remove it again. Without that removal the listener outlives the session on
   * a long-lived window's webContents, and its closure holds this manager --
   * hence the session record, its pty and its scrollback ring -- reachable
   * long after `SessionRegistry.remove` drops the roster entry. */
  onWebContentsDestroyed: () => void
}

export interface SessionSinkManagerOptions {
  backing?: SinkBacking
  /** Fed only for interactive-role flushes (RD R3's asymmetry) -- `backpressure.ts`'s `InteractiveBackpressureTracker.recordSent`. */
  onInteractiveFlush?: (viewId: number, byteLength: number) => void
  /** Called whenever a view is removed (explicit `detach()` or the automatic webContents-destroyed cleanup) -- lets the caller also clear that viewId out of its own per-view bookkeeping (e.g. the backpressure tracker). */
  onDetach?: (viewId: number) => void
  /**
   * Captures the session's scrollback ring contents at the instant a view
   * attaches (or a passive view degrades-and-resyncs), so the replay
   * boundary is snapshotted at `attach()` rather than later at
   * `getScrollback()` (RD R2, QC W-1 fix). The ring lives in
   * `SessionRegistry`'s per-session record, so it is injected as a callback
   * rather than reached into directly. */
  snapshotRing?: () => Uint8Array
}

/**
 * Per-session fan-out to every attached view (RD R2 sink portion, R4
 * coalescing). Keyed by `webContents.id` (Electron's own per-webContents
 * identity) rather than a manufactured viewId -- the same renderer can
 * attach to many sessions, and many renderers (different windows) can
 * attach to one session, both without collision.
 */
export class SessionSinkManager {
  private readonly sessionId: string
  private readonly backing: SinkBacking
  private readonly onInteractiveFlush?: (viewId: number, byteLength: number) => void
  private readonly onDetach?: (viewId: number) => void
  private readonly snapshotRing?: () => Uint8Array
  private readonly views = new Map<number, AttachedView>()

  constructor(sessionId: string, options: SessionSinkManagerOptions = {}) {
    this.sessionId = sessionId
    this.backing = options.backing ?? webContentsSinkBacking
    this.onInteractiveFlush = options.onInteractiveFlush
    this.onDetach = options.onDetach
    this.snapshotRing = options.snapshotRing
  }

  /** Registers a view (RD R2: "attach and detach are explicit registry operations"). Re-attaching an already-attached webContents is a no-op (idempotent) rather than resetting its replay state out from under a call already in flight. */
  attach(webContents: WebContents, role: SessionViewRole): void {
    if (this.views.has(webContents.id)) return
    const cadence: ViewCadence = role === 'interactive' ? 'frame' : 'throttled'
    const onWebContentsDestroyed = (): void => this.detach(webContents.id)
    this.views.set(webContents.id, {
      webContents,
      role,
      cadence,
      replayPending: true,
      // Freeze the replay boundary HERE, at attach, not later at
      // getScrollback (QC W-1): every chunk already in the ring is captured
      // in this snapshot, and every chunk that arrives after this line is
      // queued into `pending` -- the two never overlap, so the joiner's
      // replay-then-live stream is monotonic with no duplicated seam.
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
    // Severing this listener is what actually releases the session: on W1/W2 the
    // webContents outlives every session it ever showed, so a retained handler
    // keeps the whole record graph (ring included) alive for the app's lifetime.
    // Already-destroyed is the one path that arrives here with nothing to remove.
    if (!view.webContents.isDestroyed()) {
      view.webContents.removeListener('destroyed', view.onWebContentsDestroyed)
    }
    this.views.delete(viewId)
    this.onDetach?.(viewId)
  }

  /** Session removal: goes through `detach` per view (snapshot of the keys) so each flush timer is cleared and `onDetach` reaches backpressure exactly as an explicit detach does, leaving the broadcasts with no targets. */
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
   * Consumes one view's replay boundary and returns the ring snapshot that
   * was frozen at its `attach()` (or last degrade-and-resync) -- the exact
   * payload `SessionRegistry.getScrollback` hands the joiner. Then flushes
   * everything queued since that boundary and switches the view to live
   * delivery. Returning the ATTACH-time snapshot (rather than the caller
   * taking a fresh one at `getScrollback()` time) is the QC W-1 fix: the
   * replay payload and this buffered-`pending` flush share one boundary, so
   * a chunk arriving in the attach->getScrollback window lands in exactly
   * one of them -- nothing skipped, nothing duplicated, nothing reordered:
   * replay-then-live without a torn screen (RD R2).
   *
   * Returns `undefined` when the view isn't attached or its replay was
   * already consumed -- the caller then falls back to a fresh ring
   * snapshot, preserving the pre-fix behaviour for those non-joining reads.
   */
  consumeReplay(viewId: number): Uint8Array | undefined {
    const view = this.views.get(viewId)
    if (!view || !view.replayPending) return undefined
    view.replayPending = false
    const snapshot = view.replaySnapshot
    view.replaySnapshot = undefined
    this.flush(view)
    return snapshot ?? new Uint8Array(0)
  }

  /**
   * Enqueues one PTY chunk for every attached view (RD R2's single-reader
   * fan-out -- called once per `onData` chunk from `SessionRegistry`,
   * never per-view from the pty itself), then applies each view's own
   * coalescing/backlog policy (RD R4):
   * - held (queued only) while `replayPending`;
   * - a passive view whose backlog crosses `PASSIVE_DEGRADE_BYTES` is
   *   degraded and re-synced via replay -- never gated (RD R3);
   * - an interactive view whose backlog crosses the frame-cadence byte
   *   band flushes immediately rather than waiting out the timer;
   *   otherwise every view flushes on its own cadence timer.
   */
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

  /** Immediately pushes a state transition to every attached view (RD R5) -- state events are rare and always delivered promptly, never coalesced/gated the way data chunks are. */
  broadcastState(payload: SessionStatePayload): void {
    for (const view of this.views.values()) {
      this.backing.emitState(view.webContents, payload)
    }
  }

  private scheduleFlush(view: AttachedView): void {
    if (view.timer) return
    const delay = view.cadence === 'frame' ? FRAME_FLUSH_MS : THROTTLED_FLUSH_MS
    view.timer = setTimeout(() => this.flush(view), delay)
  }

  /** Batch-never-drop (RD R4): merges every pending chunk in arrival order into one contiguous buffer, splitting only at the ~256KB message cap -- never reordering, never discarding. */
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

    // Asymmetry enforced here, not by a caller remembering to check role
    // (RD R3): only an interactive view's flushed bytes ever reach the
    // backpressure tracker.
    if (view.role === 'interactive') this.onInteractiveFlush?.(view.webContents.id, combined.length)
  }

  /**
   * A passive view's own backlog overflowed (RD R3/R4) -- reset its queue
   * and mark it back into replay-pending rather than delivering a huge
   * stale batch or ever pausing the pty for its sake. The view stops
   * receiving live bytes until it (or its D:15 owner) calls
   * `sessions.getScrollback` again, which re-syncs it from a fresh
   * snapshot and resumes live delivery -- the same path a first-time
   * joiner takes.
   */
  private degradeAndResync(view: AttachedView): void {
    if (view.timer) {
      clearTimeout(view.timer)
      view.timer = null
    }
    view.pending = []
    view.pendingBytes = 0
    view.replayPending = true
    // Re-freeze the replay boundary at the degrade instant (QC W-1): the
    // chunk that triggered this overflow is already in the ring, so it is
    // captured in this fresh snapshot rather than double-delivered when the
    // view next calls getScrollback. Every chunk after this line re-queues
    // into `pending`, keeping the re-sync stream monotonic too.
    view.replaySnapshot = this.snapshotRing?.()
  }
}
