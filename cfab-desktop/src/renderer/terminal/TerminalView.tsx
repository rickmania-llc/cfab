// The xterm surface of one session. It attaches and replays the scrollback on mount, and detaches on unmount.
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
  /** Re-fits the terminal when it becomes visible, and loads or drops WebGL. */
  isVisible: boolean
  /** Called when the process exits; any exit bar is the caller's job. */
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
      ...terminalOptionsFor(getEffectiveAppearance())
    })
    const fitAddon = new FitAddon()
    const webLinksAddon = new WebLinksAddon()
    // WebGL and DOM rendering measure cells differently, so a renderer swap needs a re-fit. A size found before
    // attach reaches the pty through `attachAndReplay`.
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

    /** Acks once xterm has processed the bytes (flow control). They stay bytes: xterm decodes UTF-8 across writes. */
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

    /** `sessions.resize` takes (cols, rows); swapped arguments silently transpose the terminal. */
    function propagateResize(): void {
      fitAddon.fit()
      const { rows, cols } = terminal
      void window.cfab.sessions.resize(sessionId, cols, rows).catch(() => {})
    }

    // Listeners go on before attach(): a push that nothing is listening for is lost.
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

    // Input typed before attach() resolves is dropped, not queued.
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
      // attach before getScrollback: together they fix the replay boundary, so replay then live output never tears.
      await window.cfab.sessions.attach(sessionId, 'interactive')
      if (disposed) return
      isAttached = true
      const scrollback = await window.cfab.sessions.getScrollback(sessionId)
      if (disposed) return
      if (scrollback.length > 0) writeChunk(scrollback)
      // No resize event may have fired before the attach, so send the fitted size now.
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
      // Detach, never kill: the pty outlives this view.
      void window.cfab.sessions.detach(sessionId).catch(() => {})
      webglPolicy.dispose()
      terminal.dispose()
      terminalRef.current = null
      fitAddonRef.current = null
      webglPolicyRef.current = null
    }
    // `onExited` is left out on purpose: a new callback identity must not re-attach and replay the session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId])

  // A hidden view is 0px, so it is re-fitted when it becomes visible; WebGL is held only while visible.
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
