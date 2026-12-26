// webglPolicy (RD d9-terminal-dock R2) -- the [RESOLVED] W1 WebGL budget
// policy (FRD Resolved Decision 1; grail OQ6; plan §7): WebGL for the
// focused/visible terminal(s) only, DOM for background/collapsed ones,
// loss-safe, DOM-latched after a load-time failure. One place owns this
// discipline (this file) -- `TerminalView` only ever calls the handle
// below, never touches `WebglAddon` directly, so the budget rule can't be
// silently duplicated/drifted at a second call site.
//
// Rationale (RD R2 / plan pin 9): Chromium caps active WebGL contexts at
// ~16 per renderer process; a splittable bottom dock can hold several
// terminals, so per-terminal WebGL would race that cap and trigger LRU
// eviction storms. Focused/visible-only WebGL keeps NFR §8's fidelity
// target on the surface actually being read, at zero context cost for
// every other open terminal.
import type { Terminal } from '@xterm/xterm'
import { WebglAddon } from '@xterm/addon-webgl'

/**
 * A small debounce so rapid tab-switch/focus-blur thrash doesn't
 * repeatedly load/dispose the addon (RD Resolved Decision 1: "the plan
 * sets the exact focus/visibility debounce... the policy itself is fixed
 * and not re-opened").
 */
const TRANSITION_DEBOUNCE_MS = 120

export interface WebglPolicyHandle {
  /** Call when this terminal becomes focused/visible -- loads WebGL (try/catch, `'dom'`-latched) unless a prior load-time failure already latched. */
  onVisible(terminal: Terminal): void
  /** Call on blur/hide/dock-collapse -- disposes WebGL. Because xterm 6 has no canvas tier, `dispose()` auto-reverts to DOM: disposing the addon IS the fallback (grail Theme 7), never a second renderer construction. */
  onHidden(): void
  /** Unconditional cleanup for the owning `TerminalView`'s unmount. */
  dispose(): void
}

/**
 * `onRendererChanged` fires when the ACTIVE renderer swaps while the
 * terminal is on screen — after a successful WebGL load, and after a
 * runtime context-loss reverts to DOM. The two renderers measure cells
 * differently (observed: DOM 8.4×22px vs WebGL 8.0×16px at fontSize 14),
 * so a grid fit under one renderer under-fills the container under the
 * other — the caller re-fits on this signal (found via e2e M-1: the
 * mount-time DOM fit left 75×8 where 79 cols fit once WebGL loaded).
 * Deliberately NOT fired from the hidden/collapse dispose path: the view
 * is off screen there (possibly 0px), a fit would compute garbage, and
 * the visible-transition re-fit already covers the next show.
 */
export function createWebglPolicy(onRendererChanged?: () => void): WebglPolicyHandle {
  let addon: WebglAddon | null = null
  /** Set on a load-time failure (no WebGL2 in this host) -- latched so a background/foreground flap never keeps retrying a host that can't support it (RD R2: "latch `suggestedRenderer='dom'` to avoid flapping"). */
  let domLatched = false
  let timer: ReturnType<typeof setTimeout> | null = null

  function clearTimer(): void {
    if (timer) {
      clearTimeout(timer)
      timer = null
    }
  }

  function loadWebgl(terminal: Terminal): void {
    if (domLatched || addon) return
    try {
      const webgl = new WebglAddon()
      // Runtime context loss (RD R2): dispose reverts to DOM. A one-frame
      // reflow later, the terminal keeps working, DOM-rendered -- no
      // fallback renderer is ever constructed (grail Theme 7).
      webgl.onContextLoss(() => {
        webgl.dispose()
        if (addon === webgl) addon = null
        onRendererChanged?.()
      })
      terminal.loadAddon(webgl)
      addon = webgl
      onRendererChanged?.()
    } catch {
      // Load-time failure (no WebGL2) -- latch 'dom', never retry.
      domLatched = true
    }
  }

  function disposeWebgl(): void {
    if (!addon) return
    addon.dispose()
    addon = null
  }

  return {
    onVisible(terminal: Terminal) {
      clearTimer()
      timer = setTimeout(() => loadWebgl(terminal), TRANSITION_DEBOUNCE_MS)
    },
    onHidden() {
      clearTimer()
      timer = setTimeout(() => disposeWebgl(), TRANSITION_DEBOUNCE_MS)
    },
    dispose() {
      clearTimer()
      disposeWebgl()
    }
  }
}
