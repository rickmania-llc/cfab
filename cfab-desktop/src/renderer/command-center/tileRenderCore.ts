// tileRenderCore (RD d15-command-center R4/R7) -- the passive SessionTile's
// own construct/attach/write core. This is the "extract a framework-free,
// transport-agnostic rendering core" branch of R7/Decision 9: D:9's
// `TerminalView.tsx` is hard-wired INTERACTIVE (`sessions.attach(id,
// 'interactive')` is a literal call in that file, plus onData->write,
// fit->resize, and the ACK-driving write callback) -- reusing it for a
// read-only tile would drag in input/resize/ACK this feature must never
// exercise (Decision 2/D10: tiles are `disableStdin:true` and NEVER call
// `sessions.resize`). What IS reused from D:9, directly, unmodified (R7):
// `terminalOptionsFor` (the appearance-driven theme and font) and the
// `terminal.css`/`@xterm/xterm/css/xterm.css` stylesheets its own
// construction depends on.
//
// ⚠ Decision 7 concrete-mapping note (pre-flight pin 1 / plan Cross-Cutting
// Concerns "D:6 gap"): the RD asks for three abstract per-view operations
// -- a cadence-only "role-flip" (hover full-rate), a "deactivate/
// reactivate" (IntersectionObserver offscreen pause), and a "promote/
// demote" (zoom) -- but D:6's PUBLISHED invoke surface
// (`sessions.attach(id, role)` / `sessions.detach(id)` / `getScrollback`)
// has no distinct channel for any of the three: `SessionSinkManager.attach`
// derives cadence FROM role at attach time (`interactive` -> frame,
// `passive` -> throttled) and is a NO-OP when this webContents is already
// registered against the session (first-attach-wins -- `sinks.ts`). The
// only concrete lever this module has for every one of the three
// transitions is the SAME two-call sequence: `sessions.detach(id)` THEN
// `sessions.attach(id, role)` (+ `getScrollback` to consume the fresh
// replay boundary). Because `getScrollback`'s replay is a FULL current
// ring snapshot (not a delta), writing it onto an already-populated
// terminal without clearing first would duplicate every line already on
// screen -- so this module calls `terminal.reset()` immediately before
// each replay write. This is a working, honest mapping of the RD's
// abstract asks onto D:6's ACTUAL surface -- not a re-implementation of
// the sink/cadence/replay themselves -- but it is strictly worse than a
// dedicated cadence-only or activation-only channel would be: every
// reactivate transition pays a brief clear+rewrite of the tile's ~200-line
// scrollback (visually a fast redraw, not a component re-init -- the DOM
// `Terminal` instance itself is never disposed/reconstructed by this
// module, only its on-screen buffer). Flagged here exactly as the plan's
// pre-flight step 1 anticipates: a gap against D:6's R2/R4/R9, not a D:15
// re-implementation of the sink.
//
// ⚠ TRIAGE (QC BLOCKER, pin-8 fix): the "role-flip" for HOVER FULL-RATE is
// deliberately NOT wired to a detach->attach('interactive') path. Doing so
// enrolled the non-ACKing tile in D:6's interactive backpressure ledger
// (`sinks.ts` feeds ONLY interactive-role flushes to
// `InteractiveBackpressureTracker.recordSent`), so a hovered busy tile's
// `unacked` climbed to `HIGH_WATERMARK_CHARS` (100_000) and
// `SessionRegistry` called `pty.pause()` -- freezing the live agent, a
// direct pin-8 violation ("observers never gate the pty"). Because D:6
// conflates cadence AND backpressure enrollment into the single `role`
// field and exposes no cadence-only lever, the ONLY invariant-safe choice
// on D:6's frozen surface is to keep the tile `passive` on hover too (see
// `setFastCadence` below). `attachAs` is therefore only ever called with
// `'passive'` now -- its `role` parameter is retained solely for the
// offscreen reactivate path and a future cadence-only D:6 channel.
import { useEffect, useRef, useState } from 'react'
import { Terminal } from '@xterm/xterm'
import '@xterm/xterm/css/xterm.css'
import '../terminal/terminal.css'
import type { SessionStatePayload, SessionViewRole } from '../../shared/ipc'
import { getEffectiveAppearance, subscribeAppearance } from '../components/shared/appearanceRuntime'
import { terminalOptionsFor } from '../terminal/terminalAppearance'

/**
 * The tile's fixed viewport grid (Decision 2) -- matches `spawn.ts`'s own
 * `INITIAL_COLS`/`INITIAL_ROWS` node-pty spawn default. ⚠ D:6 gap: no
 * channel exposes a session's LIVE pty cols/rows to a passive view (no
 * `sessions.getSize()`, no dimension field on `SessionInfo`/`session:state`)
 * -- so a tile constructs at this default and renders it faithfully
 * (fixed-viewport CSS scale-to-fit, never a reflow/FitAddon/per-tile
 * resize), which coincides with the pty's ACTUAL grid only until some
 * OTHER view (the zoomed/interactive one, which owns resize) resizes it.
 * Flagged as a D:6 gap (a future `SessionInfo.cols`/`rows` or a
 * `session:state`-carried dimension would close it) -- never a D:15
 * workaround (Decision 7).
 */
export const TILE_TERMINAL_COLS = 80
export const TILE_TERMINAL_ROWS = 24

export interface PassiveTerminalHandle {
  /**
   * Records a hover full-rate REQUEST for this view (hover-in `true` /
   * hover-out `false`). ⚠ TRIAGE/pin-8: this NO LONGER flips the D:6 role to
   * `interactive` -- doing so enrolled the non-ACKing tile in D:6's
   * interactive backpressure ledger and let a hovered busy tile pause the
   * live pty (QC BLOCKER). D:6's frozen surface derives BOTH cadence and
   * backpressure from the single `role` field and exposes no cadence-only
   * lever, so the tile stays `passive` (~2fps) on hover too and can NEVER
   * gate the pty. The frame-cadence-on-hover feature is deferred as a D:6
   * gap (R2/R4/R9). Never touches input/resize either -- the tile is always
   * `disableStdin:true` and never a resize owner (Decision 2/D10).
   */
  setFastCadence: (fast: boolean) => void
}

export interface UsePassiveTerminalOptions {
  sessionId: string
  /** Suspends the D:6 attach entirely -- IntersectionObserver offscreen (R3) or this session is currently the ZOOMED/interactive view elsewhere (R5) -- without disposing the `Terminal` instance itself, so reactivation never re-inits the DOM node (R4 AC: "same DOM terminal, no re-init"). */
  active: boolean
  onExited?: (code: number | undefined) => void
}

/**
 * Constructs a REAL DOM `Terminal` (`disableStdin:true`, no addons, `~200`
 * scrollback -- R4) into `containerRef.current` and manages its D:6
 * passive attach lifecycle. Two separate effects, deliberately: the
 * Terminal's own construct/dispose is keyed ONLY on `sessionId` (mount
 * once, dispose on unmount/session change); the D:6 attach/detach
 * lifecycle is keyed on `[sessionId, active]` so an offscreen-pause/
 * reactivate (R3) or a hover role-flip (via the returned handle) NEVER
 * tears down or reconstructs the DOM `Terminal` -- only the IPC
 * attachment/cadence changes.
 */
export function usePassiveTerminal(
  containerRef: React.RefObject<HTMLDivElement | null>,
  { sessionId, active, onExited }: UsePassiveTerminalOptions
): PassiveTerminalHandle {
  const terminalRef = useRef<Terminal | null>(null)
  const attachedRef = useRef(false)
  const roleRef = useRef<SessionViewRole>('passive')
  // Records the latest hover full-rate request (see `setFastCadence`). The
  // tile stays `passive` regardless (pin-8); this is the single seam a
  // future cadence-only D:6 channel would consume to raise cadence without
  // enrolling in the interactive backpressure ledger.
  const requestedFastCadenceRef = useRef(false)
  const implRef = useRef<PassiveTerminalHandle>({ setFastCadence: () => {} })
  // A STABLE wrapper object (computed once via `useState`'s lazy
  // initializer, never a `useRef` read at render time -- refs may only be
  // read inside effects/handlers, not synchronously during render) --
  // delegates to `implRef.current`, which the attach-lifecycle effect below
  // keeps up to date. Returning `implRef.current` directly would hand the
  // caller a snapshot frozen at whatever render happened to run first,
  // before that effect has ever populated it; `setFastCadence`'s OWN body
  // only reads `implRef.current` when actually invoked (a hover handler),
  // never during render.
  const [stableHandle] = useState<PassiveTerminalHandle>(() => ({
    setFastCadence: (fast) => implRef.current.setFastCadence(fast)
  }))

  // Effect 1 -- construct/dispose the Terminal instance, keyed ONLY on
  // sessionId (see header comment).
  useEffect(() => {
    const container = containerRef.current
    if (!container) return

    const terminal = new Terminal({
      ...terminalOptionsFor(getEffectiveAppearance()),
      cursorBlink: false,
      disableStdin: true,
      scrollback: 200,
      cols: TILE_TERMINAL_COLS,
      rows: TILE_TERMINAL_ROWS
    })
    terminal.open(container)
    terminalRef.current = terminal

    // Theme and font only: a tile is never a resize owner, and SessionTile's observer re-scales it.
    const unsubAppearance = subscribeAppearance((appearance) => {
      const options = terminalOptionsFor(appearance)
      terminal.options.theme = options.theme
      terminal.options.fontFamily = options.fontFamily
      terminal.options.fontSize = options.fontSize
    })

    const unsubData = window.cfab.events.on('session:data', (payload) => {
      if (payload.id !== sessionId || !attachedRef.current) return
      terminal.write(payload.chunk)
    })
    const unsubState = window.cfab.events.on('session:state', (payload: SessionStatePayload) => {
      if (payload.id !== sessionId) return
      if (payload.state === 'exited') {
        terminal.writeln(`\r\n\x1b[2m Process exited with code ${payload.meta?.exitCode ?? 0}\x1b[0m`)
        onExited?.(payload.meta?.exitCode)
      }
    })

    return () => {
      unsubAppearance()
      unsubData()
      unsubState()
      terminal.dispose()
      terminalRef.current = null
    }
    // `onExited` is read once at mount time -- a fresh effect run would
    // dispose/reconstruct the Terminal for an inline callback identity
    // change, which no caller needs (mirrors TerminalView.tsx's own
    // convention for the same reason).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId])

  // Effect 2 -- the D:6 attach/detach lifecycle, keyed on [sessionId, active].
  useEffect(() => {
    let cancelled = false

    async function attachAs(role: SessionViewRole): Promise<void> {
      const terminal = terminalRef.current
      if (!terminal) return
      // Detach first: D:6's `attach()` is a no-op when this webContents is
      // already registered for this session (first-attach-wins) -- see
      // module header. Safe/idempotent when nothing was attached yet.
      await window.cfab.sessions.detach(sessionId).catch(() => {})
      if (cancelled) return
      await window.cfab.sessions.attach(sessionId, role).catch(() => {})
      if (cancelled) return
      attachedRef.current = true
      roleRef.current = role
      const scrollback = await window.cfab.sessions.getScrollback(sessionId).catch(() => new Uint8Array(0))
      if (cancelled) return
      // Clear before replay -- the ring snapshot is a FULL current read,
      // not a delta (see module header's D:6-gap note).
      terminal.reset()
      if (scrollback.length > 0) terminal.write(scrollback)
    }

    implRef.current = {
      setFastCadence(fast) {
        // ⚠ pin-8 invariant ("observers never gate the pty"): a non-zoomed
        // tile MUST NEVER attach as role `interactive`. On D:6's frozen
        // surface `interactive` means BOTH frame cadence AND enrollment in
        // the interactive backpressure ledger (`sinks.ts` feeds only an
        // interactive view's flushed bytes to `recordSent`). A tile is
        // `disableStdin:true` and never acks, so an interactive-role tile's
        // `unacked` climbs to `HIGH_WATERMARK_CHARS` and `SessionRegistry`
        // calls `pty.pause()` -- freezing the very agent being watched (QC
        // BLOCKER). So hover records intent ONLY; the view stays `passive`
        // and cannot reach `pty.pause()` by construction (a passive flush
        // never calls `recordSent`, so this view's `maxUnacked` stays 0).
        // Frame-cadence-on-hover WITHOUT backpressure is a D:6 gap (no third
        // role / no cadence arg / no observer opt-out); when D:6 exposes a
        // cadence-only channel it wires in HERE, keeping role `passive`.
        requestedFastCadenceRef.current = fast
      }
    }

    if (active) void attachAs(roleRef.current)

    return () => {
      cancelled = true
      if (attachedRef.current) {
        attachedRef.current = false
        void window.cfab.sessions.detach(sessionId).catch(() => {})
      }
    }
  }, [sessionId, active])

  return stableHandle
}
