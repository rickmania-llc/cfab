// WebGL only for visible terminals, DOM rendering for the rest: Chromium caps active WebGL contexts at about 16
// per renderer process, and one per terminal would run into that and evict each other's.
import type { Terminal } from '@xterm/xterm'
import { WebglAddon } from '@xterm/addon-webgl'

/** So rapid tab switching does not load and dispose the addon over and over. */
const TRANSITION_DEBOUNCE_MS = 120

export interface WebglPolicyHandle {
  /** Loads WebGL, unless an earlier load already failed. */
  onVisible(terminal: Terminal): void
  /** The same at once, for a caller about to measure: true when it changed the renderer, which is then not reported. */
  loadNow(terminal: Terminal): boolean
  /** Disposes WebGL; xterm then goes back to DOM rendering by itself. */
  onHidden(): void
  dispose(): void
}

/**
 * `onRendererChanged` fires after a WebGL load or a context-loss revert: the renderers measure cells differently
 * (DOM 8.4x22px, WebGL 8.0x16px at size 14), so the caller must re-fit. Not fired on hide, where the view may be 0px.
 */
export function createWebglPolicy(onRendererChanged?: () => void): WebglPolicyHandle {
  let addon: WebglAddon | null = null
  /** Set when WebGL fails to load (no WebGL2), so it is not retried on every show. */
  let domLatched = false
  /** The caller measures after a loss too, and must not bring back at once what the browser just took away. */
  let isLost = false
  let timer: ReturnType<typeof setTimeout> | null = null

  function clearTimer(): void {
    if (timer) {
      clearTimeout(timer)
      timer = null
    }
  }

  function loadWebgl(terminal: Terminal): boolean {
    if (domLatched || addon) return false
    try {
      const webgl = new WebglAddon()
      webgl.onContextLoss(() => {
        webgl.dispose()
        isLost = true
        if (addon === webgl) addon = null
        onRendererChanged?.()
      })
      terminal.loadAddon(webgl)
      addon = webgl
      return true
    } catch {
      domLatched = true
      return false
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
      timer = setTimeout(() => {
        if (loadWebgl(terminal)) onRendererChanged?.()
      }, TRANSITION_DEBOUNCE_MS)
    },
    loadNow: (terminal) => !isLost && loadWebgl(terminal),
    onHidden() {
      isLost = false
      clearTimer()
      timer = setTimeout(() => disposeWebgl(), TRANSITION_DEBOUNCE_MS)
    },
    dispose() {
      clearTimer()
      disposeWebgl()
    }
  }
}
