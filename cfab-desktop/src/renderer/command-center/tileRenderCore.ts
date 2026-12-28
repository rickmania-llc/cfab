// The read-only terminal behind a tile. `TerminalView` is not reused, as it takes input and offers a size.
// A tile is always `passive`: it cannot type, change the session's size or hold an agent of the app back.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Terminal } from '@xterm/xterm'
import '@xterm/xterm/css/xterm.css'
import '../terminal/terminal.css'
import type { SessionViewPayload } from '../../shared/ipc'
import { getEffectiveAppearance, subscribeAppearance } from '../components/shared/appearanceRuntime'
import { terminalOptionsFor } from '../terminal/terminalAppearance'
import { terminalFacts } from '../terminal/terminalProbe'

/**
 * The default size of a new pty (`spawn.ts`). A tile cannot read the real size of a session the app holds, so its
 * picture can differ once another view has resized the pty. A helper says the size.
 */
const TILE_TERMINAL_COLS = 80
const TILE_TERMINAL_ROWS = 24

export interface UsePassiveTerminalOptions {
  sessionId: string
  isHeld: boolean
  /** Another start of the same session has another helper to join. */
  startedAt: number
  /** Whether the tile is in sight. */
  isShown: boolean
  isPageShown: boolean
}

export interface PassiveTerminal {
  /** Why the picture shows nothing new any more. */
  told: SessionViewPayload | null
  tryAgain: () => void
}

let lastKey = 0

/** A read-only `Terminal` that lives as long as the session's start; only the attachment follows what can be seen. */
export function usePassiveTerminal(
  containerRef: React.RefObject<HTMLDivElement | null>,
  { sessionId, isHeld, startedAt, isShown, isPageShown }: UsePassiveTerminalOptions
): PassiveTerminal {
  const seenRef = useRef({ isShown, isPageShown })
  const tellSeenRef = useRef<() => void>(() => {})
  const tryAgainRef = useRef<() => void>(() => {})
  const [told, setTold] = useState<SessionViewPayload | null>(null)

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    const key = `tile-${(lastKey += 1)}`
    let isAttached = false

    const terminal = new Terminal({
      ...terminalOptionsFor(getEffectiveAppearance()),
      cursorBlink: false,
      disableStdin: true,
      scrollback: 200,
      cols: TILE_TERMINAL_COLS,
      rows: TILE_TERMINAL_ROWS
    })
    terminal.open(container)

    // Theme and font only: a tile is never a resize owner, and SessionTile's observer re-scales it.
    const unsubAppearance = subscribeAppearance((appearance) => {
      const options = terminalOptionsFor(appearance)
      terminal.options.theme = options.theme
      terminal.options.fontFamily = options.fontFamily
      terminal.options.fontSize = options.fontSize
    })

    const unsubData = window.cfab.events.on('session:data', ({ id, chunk }) => {
      if (id !== sessionId || !isAttached) return
      // A helper's next piece waits for this answer.
      terminal.write(chunk, () => {
        if (isHeld) void window.cfab.sessions.ack(sessionId, chunk.length).catch(() => {})
      })
    })

    const unsubView = window.cfab.events.on('session:view', (payload: SessionViewPayload) => {
      const { id, what, cols, rows } = payload
      if (id !== sessionId || !isAttached) return
      if (what === 'lost' || what === 'refused') setTold(payload)
      if (what !== 'opening' && what !== 'size') return
      if (what === 'opening') setTold(null)
      if (what === 'opening' && !isHeld) return void takeReplay().catch(() => {})
      terminal.write('', () => {
        if (what === 'opening') terminal.reset()
        if (cols && rows) terminal.resize(cols, rows)
      })
    })

    const unsubState = window.cfab.events.on('session:state', (payload) => {
      if (payload.id !== sessionId || payload.state !== 'exited') return
      terminal.writeln(`\r\n\x1b[2m Process exited with code ${payload.meta?.exitCode ?? 0}\x1b[0m`)
    })

    function seenNow(): { isShown: boolean; isPageShown: boolean; isDocumentVisible: boolean } {
      return { ...seenRef.current, isDocumentVisible: document.visibilityState === 'visible' }
    }

    async function attach(): Promise<void> {
      isAttached = true
      try {
        await window.cfab.sessions.attach(sessionId, 'passive', {
          key, cols: TILE_TERMINAL_COLS, rows: TILE_TERMINAL_ROWS, px: [0, 0], facts: terminalFacts(), seen: seenNow()
        })
      } catch {
        if (isAttached) setTold({ id: sessionId, what: 'lost' })
        isAttached = false
        return
      }
      if (isHeld) return
      if (isAttached) setTold(null)
      await takeReplay()
    }

    async function takeReplay(): Promise<void> {
      const scrollback = await window.cfab.sessions.getScrollback(sessionId)
      if (!isAttached) return
      // The replay is the whole scrollback, not a delta, so clear the screen first.
      terminal.reset()
      for (const { bytes } of scrollback) terminal.write(bytes)
    }

    function detach(): void {
      if (!isAttached) return
      isAttached = false
      void window.cfab.sessions.detach(sessionId, key).catch(() => {})
    }

    /** Main joins a helper for the tile and lets go by itself; the app's own output is sent as long as a tile is attached. */
    function tellSeen(): void {
      const { isShown: isInSight, isPageShown: isOnShownPage } = seenRef.current
      if (isHeld && isAttached) void window.cfab.sessions.show(sessionId, key, seenNow()).catch(() => {})
      else if (isHeld || (isInSight && isOnShownPage)) {
        if (!isAttached) void attach().catch(() => {})
      } else {
        detach()
      }
    }

    tellSeenRef.current = tellSeen
    tryAgainRef.current = () => {
      detach()
      setTold(null)
      void attach().catch(() => {})
    }
    tellSeen()
    document.addEventListener('visibilitychange', tellSeen)

    return () => {
      document.removeEventListener('visibilitychange', tellSeen)
      tellSeenRef.current = () => {}
      tryAgainRef.current = () => {}
      unsubAppearance()
      unsubData()
      unsubView()
      unsubState()
      detach()
      terminal.dispose()
    }
  }, [containerRef, sessionId, isHeld, startedAt])

  useEffect(() => {
    seenRef.current = { isShown, isPageShown }
    tellSeenRef.current()
  }, [isShown, isPageShown])

  const tryAgain = useCallback(() => tryAgainRef.current(), [])
  return { told, tryAgain }
}
