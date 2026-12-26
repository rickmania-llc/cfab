// TerminalView (RD d9-terminal-dock R1; WebGL wiring added R2, re-fit
// wiring extended R8). PORT of `ClaudeTerminal.tsx`
// (`cfab-ui/frontend/src/components/terminal/ClaudeTerminal.tsx`,
// re-implemented, never imported -- Port-Source Facts): the xterm surface
// structure ports verbatim; only the transport rows change, per
// ui-port-inventory grail's Transport Contract B:
//   - output: `session:data` (raw `Uint8Array`, no envelope) -> `terminal.write(chunk, cb)`,
//     the `cb` driving D:6's ACK counter (R1/R8).
//   - input:  `terminal.onData` -> `sessions.write(id, data)`, raw pass-through (R1).
//   - resize: `fitAddon.fit()` -> the UI/wire `{rows, cols}` -> **`sessions.resize(id, cols, rows)`**
//     -- the ARG-ORDER FLIP happens at exactly this one boundary (plan pin 4 /
//     Contract B / D:6 RD R9), never re-flipped downstream.
//   - replay: `sessions.getScrollback(id)` written before live delivery
//     replaces the port's `\r`-wake resume hack.
//   - exit/error: driven by `session:state`, never an inline JSON data frame.
// Session id + lifecycle come from D:6 (`sessions.spawn`'s `SessionInfo.id`)
// -- the port's client-side `crypto.randomUUID()` and its `?prompt=`/
// `?session_id=` WebSocket URL encoding are dropped entirely (Contract B).
//
// Pre-flight (plan's un-numbered step) confirmed against the executed
// scaffold before this file was created:
//   1. Renderer-root: `src/renderer/terminal/` (flat, not `.../src/...`) --
//      matches D:7 (`src/renderer/workbench/`) and D:8
//      (`src/renderer/components/shared/`) exactly.
//   3. D:7's panel registry is a plain `components: Record<name, FC>` entry
//      (`panelRegistry.ts`), and `renderer:'always'` is ALREADY declared for
//      the `terminal` type name (`ALWAYS_RENDER_PANEL_NAMES`) and set per
//      canned-perspective-JSON panel entry -- R8 (`TerminalPanel.tsx`) only
//      needs to register the FC, not touch that policy.
//
// R2 (a later commit) layers the WebGL policy + the `buildTerminalTheme`
// port onto this same file; this commit proves the transport swap on plain
// DOM rendering first (the plan's own sequencing rationale).
import { useEffect, useRef } from 'react'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { WebLinksAddon } from '@xterm/addon-web-links'
import '@xterm/xterm/css/xterm.css'
import './terminal.css'
import { CHAR_COUNT_ACK_SIZE } from '../../shared/ipc'
import type { SessionStatePayload } from '../../shared/ipc'
import { getEffectiveAppearance, subscribeAppearance } from '../components/shared/appearanceRuntime'
import { terminalOptionsFor } from './terminalAppearance'
import { createWebglPolicy, type WebglPolicyHandle } from './webglPolicy'
import { isAgentLaunchModalActive } from './modalActive'

export interface TerminalViewProps {
  sessionId: string
  /** Panel-visible AND this session's own tab is the active one (R8) -- drives the FitAddon re-fit + (R2) the WebGL load/dispose transition. */
  isVisible: boolean
  /** `session:state('exited', {code})` for this session (R3's exited tab/bar treatment is the caller's job, not this view's). */
  onExited?: (code: number | undefined) => void
}

export function TerminalView({ sessionId, isVisible, onExited }: TerminalViewProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const terminalRef = useRef<Terminal | null>(null)
  const fitAddonRef = useRef<FitAddon | null>(null)
  const webglPolicyRef = useRef<WebglPolicyHandle | null>(null)
  const isVisibleRef = useRef(isVisible)

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    let disposed = false
    let isAttached = false
    let ackAccumulator = 0

    const terminal = new Terminal({
      cursorBlink: true,
      // xterm 6 breaking changes accounted (grail "D:8" Rec 1): the canvas
      // renderer is removed (DOM by default; WebGL loads only while
      // focused/visible, via webglPolicy below) -- this port never sets
      // `overviewRulerWidth` (renamed `overviewRuler` in xterm 6) or any
      // other xterm-5-era option, so there is nothing to rename; noted
      // here so this check is not re-run.
      ...terminalOptionsFor(getEffectiveAppearance())
    })
    const fitAddon = new FitAddon()
    const webLinksAddon = new WebLinksAddon()
    // Re-fit when the active renderer swaps (WebGL load / context-loss
    // revert): the two renderers measure cells differently, so the grid
    // must be re-fit to the same container under the new metrics — pre-
    // attach the corrected grid reaches the pty via `attachAndReplay`'s
    // trailing `propagateResize()`, post-attach it propagates here.
    const webglPolicy = createWebglPolicy(() => {
      if (disposed) return
      if (isAttached) propagateResize()
      else fitAddon.fit()
    })
    terminal.loadAddon(fitAddon)
    terminal.loadAddon(webLinksAddon)
    terminal.open(container)

    terminalRef.current = terminal
    fitAddonRef.current = fitAddon
    webglPolicyRef.current = webglPolicy

    setTimeout(() => fitAddon.fit(), 10)

    /** ACK-driving write (R1/R8): xterm decodes UTF-8 statefully across writes; the `cb` accumulates processed bytes/chars and emits `session:ack` at D:6's `CHAR_COUNT_ACK_SIZE` granularity. Bytes stay bytes going in -- `chunk` is never decoded/base64'd here. */
    function writeChunk(chunk: Uint8Array): void {
      terminal.write(chunk, () => {
        ackAccumulator += chunk.length
        if (ackAccumulator >= CHAR_COUNT_ACK_SIZE) {
          const n = ackAccumulator
          ackAccumulator = 0
          void window.cfab.sessions.ack(sessionId, n).catch(() => {})
        }
      })
    }

    /** The ONE resize boundary (plan pin 4 / Contract B / D:6 RD R9): the UI/wire event is `{rows, cols}`; the IPC signature is `(cols, rows)` -- flipped HERE, never re-flipped downstream. A wrong order silently transposes every terminal. */
    function propagateResize(): void {
      fitAddon.fit()
      const { rows, cols } = terminal
      void window.cfab.sessions.resize(sessionId, cols, rows).catch(() => {})
    }

    // Live-delivery + state listeners are registered BEFORE `attach()` is
    // even called (not just before the replay read) -- an IPC push with no
    // renderer-side listener yet registered is simply lost, so subscribing
    // first is what guarantees no chunk in the attach->replay window is
    // ever dropped.
    const unsubData = window.cfab.events.on('session:data', (payload) => {
      if (payload.id !== sessionId) return
      writeChunk(payload.chunk)
    })

    const unsubState = window.cfab.events.on('session:state', (payload: SessionStatePayload) => {
      if (payload.id !== sessionId) return
      if (payload.meta?.error) {
        terminal.writeln(`\r\n\x1b[31m Error: ${payload.meta.error.message}\x1b[0m`)
      }
      if (payload.state === 'exited') {
        terminal.writeln(`\r\n\x1b[2m Process exited with code ${payload.meta?.exitCode ?? 0}\x1b[0m`)
        onExited?.(payload.meta?.exitCode)
      }
    })

    // Keystrokes -> pty, raw pass-through, no interpretation (R1, full TUI
    // fidelity -- NFR §8). Dropped (never queued) if it arrives before
    // `attach()` resolves -- a vanishingly unlikely race (a single IPC round
    // trip), and this view is never the sole place a user could re-type.
    terminal.onData((data) => {
      if (isAgentLaunchModalActive()) return
      if (!isAttached) return
      void window.cfab.sessions.write(sessionId, data).catch(() => {})
    })

    const resizeObserver = new ResizeObserver(() => {
      if (isAttached) propagateResize()
    })
    resizeObserver.observe(container)

    // A hidden view is skipped: a fit at 0px computes garbage, and the visible-transition re-fit covers it.
    let refitFrame = 0
    const unsubAppearance = subscribeAppearance((appearance) => {
      const options = terminalOptionsFor(appearance)
      terminal.options.theme = options.theme
      terminal.options.fontFamily = options.fontFamily
      terminal.options.fontSize = options.fontSize
      terminal.clearTextureAtlas()
      cancelAnimationFrame(refitFrame)
      refitFrame = requestAnimationFrame(() => {
        if (disposed || !isVisibleRef.current) return
        if (isAttached) propagateResize()
        else fitAddon.fit()
      })
    })

    async function attachAndReplay(): Promise<void> {
      // `attach` before `getScrollback` (SessionRegistry's own contract):
      // together they freeze the replay boundary so replay-then-live never
      // tears, and it lets a late `session:data` land in `pending` (main
      // side) rather than being missed.
      await window.cfab.sessions.attach(sessionId, 'interactive')
      if (disposed) return
      isAttached = true
      const scrollback = await window.cfab.sessions.getScrollback(sessionId)
      if (disposed) return
      // Replay-then-live, no `\r`-wake hack (Contract B) -- the screen
      // restores from the exact bytes D:6 buffered, not a synthetic
      // keystroke.
      if (scrollback.length > 0) writeChunk(scrollback)
      // Size the pty to the already-fitted terminal once attached, in case
      // no resize event fired during the brief pre-attach window.
      propagateResize()
    }
    void attachAndReplay().catch((err: unknown) => {
      console.error(`[terminal] failed to attach session ${sessionId}:`, err)
    })

    terminal.focus()

    return () => {
      disposed = true
      resizeObserver.disconnect()
      cancelAnimationFrame(refitFrame)
      unsubAppearance()
      unsubData()
      unsubState()
      // Detach, never kill -- the pty survives this view's unmount (R8's
      // persist-on-close; killing is an explicit R6 action only).
      void window.cfab.sessions.detach(sessionId).catch(() => {})
      webglPolicy.dispose()
      terminal.dispose()
      terminalRef.current = null
      fitAddonRef.current = null
      webglPolicyRef.current = null
    }
    // `onExited` is read once at mount time (a fresh
    // effect run would re-attach/replay the whole session for an inline
    // callback identity change, which no caller needs) -- both are stable
    // per session in every caller of this view.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId])

  // R8 (re-fit) + R2 (the WebGL focus/visibility transition) share this one
  // `isVisible` signal -- re-fit (+ propagate the resize) whenever this
  // view transitions to visible (a hidden `renderer:'always'` panel/tab is
  // 0px until this fires: drag-resize/tab-switch/dock-expand all land
  // here), and load/dispose WebGL on the same transition (R2's W1 budget
  // policy: focused/visible-only WebGL, DOM for background/collapsed).
  useEffect(() => {
    isVisibleRef.current = isVisible
    const fitAddon = fitAddonRef.current
    const terminal = terminalRef.current
    const webglPolicy = webglPolicyRef.current
    if (!fitAddon || !terminal || !webglPolicy) return

    if (isVisible) {
      fitAddon.fit()
      const { rows, cols } = terminal
      void window.cfab.sessions.resize(sessionId, cols, rows).catch(() => {})
      webglPolicy.onVisible(terminal)
    } else {
      webglPolicy.onHidden()
    }
  }, [isVisible, sessionId])

  return <div ref={containerRef} className="cfab-terminal-view" />
}

export default TerminalView
