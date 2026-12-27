// The read-only terminal behind a tile. `TerminalView` is not reused, as it takes input, resizes the pty and
// acknowledges output. A tile stays `passive`, also on hover: an `interactive` view counts towards backpressure,
// and since a tile never acknowledges, the pty would be paused.
import { useEffect, useRef, useState } from 'react'
import { Terminal } from '@xterm/xterm'
import '@xterm/xterm/css/xterm.css'
import '../terminal/terminal.css'
import type { SessionStatePayload, SessionViewRole } from '../../shared/ipc'
import { getEffectiveAppearance, subscribeAppearance } from '../components/shared/appearanceRuntime'
import { terminalOptionsFor } from '../terminal/terminalAppearance'

/**
 * The default size of a new pty (`spawn.ts`). A tile cannot read the session's real size, so its picture can differ
 * once another view has resized the pty.
 */
export const TILE_TERMINAL_COLS = 80
export const TILE_TERMINAL_ROWS = 24

export interface PassiveTerminalHandle {
  /** Records a hover request for a faster feed. The only faster role is `interactive`, which a tile must not take. */
  setFastCadence: (fast: boolean) => void
}

export interface UsePassiveTerminalOptions {
  sessionId: string
  /** False detaches from the session (offscreen, or zoomed) but keeps the `Terminal`. */
  active: boolean
  onExited?: (code: number | undefined) => void
}

/** A read-only `Terminal` that lives as long as `sessionId`; only the attachment follows `active`. */
export function usePassiveTerminal(
  containerRef: React.RefObject<HTMLDivElement | null>,
  { sessionId, active, onExited }: UsePassiveTerminalOptions
): PassiveTerminalHandle {
  const terminalRef = useRef<Terminal | null>(null)
  const attachedRef = useRef(false)
  const roleRef = useRef<SessionViewRole>('passive')
  const requestedFastCadenceRef = useRef(false)
  const implRef = useRef<PassiveTerminalHandle>({ setFastCadence: () => {} })
  // A stable handle: returning `implRef.current` would give the caller the empty one from the first render.
  const [stableHandle] = useState<PassiveTerminalHandle>(() => ({
    setFastCadence: (fast) => implRef.current.setFastCadence(fast)
  }))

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
    // `onExited` is left out: an inline callback would rebuild the terminal on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId])

  useEffect(() => {
    let cancelled = false

    async function attachAs(role: SessionViewRole): Promise<void> {
      const terminal = terminalRef.current
      if (!terminal) return
      // `attach` is ignored while this window is already attached, so detach first.
      await window.cfab.sessions.detach(sessionId).catch(() => {})
      if (cancelled) return
      await window.cfab.sessions.attach(sessionId, role).catch(() => {})
      if (cancelled) return
      attachedRef.current = true
      roleRef.current = role
      const scrollback = await window.cfab.sessions.getScrollback(sessionId).catch(() => new Uint8Array(0))
      if (cancelled) return
      // The replay is the whole scrollback, not a delta, so clear the screen first.
      terminal.reset()
      if (scrollback.length > 0) terminal.write(scrollback)
    }

    implRef.current = {
      setFastCadence(fast) {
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
