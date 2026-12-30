// The xterm surface of one session, whoever holds it. It attaches when it has a size and detaches on unmount.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { WebLinksAddon } from '@xterm/addon-web-links'
import '@xterm/xterm/css/xterm.css'
import './terminal.css'
import { CHAR_COUNT_ACK_SIZE } from '../../shared/ipc'
import type { PixelSize, SessionAttached, SessionStatePayload, SessionViewPayload, ViewSeen } from '../../shared/ipc'
import { ContextMenu } from '../components/shared'
import { getEffectiveAppearance, subscribeAppearance } from '../components/shared/appearanceRuntime'
import { terminalOptionsFor } from './terminalAppearance'
import { addClipboardKeys, copySelection, pasteInto } from './terminalClipboard'
import { terminalFacts } from './terminalProbe'
import { noteOwnSize } from './viewStore'
import { ParkedLayer, ViewNotice } from './ViewNotice'
import { createWebglPolicy, type WebglPolicyHandle } from './webglPolicy'
import { isAgentLaunchModalActive, isDialogAbove } from './modalActive'
import { movesCursor, resizeWithCursor } from '../../shared/terminal/resizeCursor'

export interface TerminalViewProps {
  sessionId: string
  /** Re-fits the terminal when it becomes visible, and loads or drops WebGL. */
  isVisible: boolean
}

interface ViewHandle {
  terminal: Terminal
  webglPolicy: WebglPolicyHandle
  /** Tells main whether anybody can see this view. */
  tellSeen: () => void
  tryAgain: () => void
  isAgent: () => boolean
}

let lastKey = 0

const CLOSING_DIALOG_MS = 100

/** Only what is on the screen has a size: with a box of zero pixels the fit add-on says 2 columns and 1 row. */
function measure(terminal: Terminal, fitAddon: FitAddon, container: HTMLElement): { cols: number; rows: number; px: PixelSize } | null {
  if (container.clientWidth === 0 || container.clientHeight === 0) return null
  const proposed = fitAddon.proposeDimensions()
  const screen = terminal.element?.querySelector('.xterm-screen')
  if (!proposed || !screen || !Number.isFinite(proposed.cols) || !Number.isFinite(proposed.rows)) return null
  const px: PixelSize = [
    Math.round((screen.clientWidth / terminal.cols) * proposed.cols),
    Math.round((screen.clientHeight / terminal.rows) * proposed.rows)
  ]
  return px[0] > 0 && px[1] > 0 ? { cols: proposed.cols, rows: proposed.rows, px } : null
}

/** Puts what the agent copied into the clipboard. A window without the focus may not do that, which is no error. */
function copyFromAgent(data: string): void {
  const text = data.slice(data.indexOf(';') + 1)
  if (text === '?' || text === '') return
  try {
    const bytes = Uint8Array.from(atob(text), (character) => character.charCodeAt(0))
    void navigator.clipboard.writeText(new TextDecoder().decode(bytes)).catch(() => {})
  } catch {
    // Not base64: there is nothing to copy.
  }
}

export function TerminalView({ sessionId, isVisible }: TerminalViewProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const viewRef = useRef<ViewHandle | null>(null)
  const isVisibleRef = useRef(isVisible)
  const [told, setTold] = useState<SessionViewPayload | null>(null)
  const [parked, setParked] = useState<SessionViewPayload | null>(null)
  const [menu, setMenu] = useState<{ x: number; y: number; hasSelection: boolean } | null>(null)

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    let disposed = false
    let isAsked = false
    let by: SessionAttached['by'] | null = null
    let isShell = false
    let key = ''
    let ackAccumulator = 0
    let isReplaying = false
    let isRepeating = false

    const terminal = new Terminal({
      cursorBlink: true,
      ...terminalOptionsFor(getEffectiveAppearance())
    })
    const fitAddon = new FitAddon()
    const webLinksAddon = new WebLinksAddon()
    // WebGL and DOM rendering measure cells differently, so a renderer swap needs a re-fit.
    const webglPolicy = createWebglPolicy(() => {
      if (!disposed) refit()
    })
    terminal.loadAddon(fitAddon)
    terminal.loadAddon(webLinksAddon)
    terminal.open(container)
    const removeClipboardKeys = addClipboardKeys(terminal, container)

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

    /** In the callback of a write: what came before is drawn at the old size, what comes after at the new one. */
    function takeSize({ what, cols, rows }: SessionViewPayload): void {
      terminal.write('', () => {
        if (disposed) return
        if (what === 'opening') terminal.reset()
        if (cols && rows) resizeWithCursor(terminal, cols, rows)
      })
    }

    /** Main is told after the change, so that nothing drawn for the new size can come before it. */
    function takeOwnSize({ cols, rows }: { cols: number; rows: number }): void {
      terminal.write('', () => {
        if (disposed) return
        resizeWithCursor(terminal, cols, rows)
        void window.cfab.sessions.resize(sessionId, cols, rows, undefined, key).catch(() => {})
        noteOwnSize(sessionId, cols, rows)
      })
    }

    /** WebGL comes first: its characters are narrower, and a size measured before it would cost the agent a second redraw. */
    function sizeNow(): ReturnType<typeof measure> {
      const size = measure(terminal, fitAddon, container as HTMLElement)
      return size && isVisibleRef.current && webglPolicy.loadNow(terminal) ? measure(terminal, fitAddon, container as HTMLElement) : size
    }

    /** The app's own terminal takes the size of the view; to a helper it is an offer, and `session:view` answers. */
    function refit(): void {
      if (by === null) return attach()
      if (by === 'app') {
        // A replay takes the sizes of its output and is fitted at its end.
        if (isReplaying) return
        if (movesCursor(by, isShell)) {
          const size = fitAddon.proposeDimensions()
          if (size && Number.isFinite(size.cols) && Number.isFinite(size.rows)) takeOwnSize(size)
          return
        }
        fitAddon.fit()
        // `sessions.resize` takes (cols, rows); swapped arguments silently transpose the terminal.
        void window.cfab.sessions.resize(sessionId, terminal.cols, terminal.rows, undefined, key).catch(() => {})
        noteOwnSize(sessionId, terminal.cols, terminal.rows)
        return
      }
      const size = sizeNow()
      if (size) void window.cfab.sessions.resize(sessionId, size.cols, size.rows, size.px, key).catch(() => {})
    }

    function seenNow(): ViewSeen {
      return {
        isShown: isVisibleRef.current,
        isPageShown: true,
        isDocumentVisible: document.visibilityState === 'visible'
      }
    }

    /** The size goes first: main joins with the last one it got. */
    function tellSeen(): void {
      const seen = seenNow()
      if (seen.isShown) refit()
      if (isAsked) void window.cfab.sessions.show(sessionId, key, seen).catch(() => {})
    }

    function hasFocus(): boolean {
      return document.hasFocus() && document.activeElement === terminal.textarea
    }

    function reportFocus(): void {
      if (isAsked) void window.cfab.sessions.focus(sessionId, hasFocus()).catch(() => {})
    }

    /** Waits for a size: a view that is not on the screen has none and must not be counted. */
    function attach(): void {
      const size = isAsked || disposed ? null : sizeNow()
      if (!size) return
      isAsked = true
      key = `view-${(lastKey += 1)}`
      void window.cfab.sessions.attach(sessionId, 'interactive', { key, ...size, facts: terminalFacts(), seen: seenNow() }).then(
        (answer) => (disposed ? undefined : attached(answer)),
        () => {
          if (!disposed) setTold({ id: sessionId, what: 'lost' })
        }
      )
      reportFocus()
    }

    async function attached(answer: SessionAttached): Promise<void> {
      by = answer.by
      isShell = by === 'app' && !answer.isAgent
      if (by === 'app') await takeReplay()
    }

    /** Only after a join: together they fix the boundary, so replay then live output never tears. */
    async function takeReplay(): Promise<void> {
      const pieces = await window.cfab.sessions.getScrollback(sessionId)
      if (disposed) return
      isReplaying = true
      for (const { cols, rows, bytes, isAnswered } of pieces) {
        terminal.write('', () => {
          isRepeating = isAnswered
          if (disposed || !cols || !rows) return
          if (movesCursor('app', isShell)) resizeWithCursor(terminal, cols, rows)
          else terminal.resize(cols, rows)
        })
        writeChunk(bytes)
      }
      terminal.write('', () => {
        isRepeating = false
        isReplaying = false
        if (!disposed) refit()
      })
    }

    // Listeners go on before attach(): a push that nothing is listening for is lost.
    const unsubData = window.cfab.events.on('session:data', (payload) => {
      if (payload.id === sessionId) writeChunk(payload.chunk)
    })

    const unsubState = window.cfab.events.on('session:state', (payload: SessionStatePayload) => {
      if (payload.id !== sessionId) return
      if (payload.meta?.error) {
        terminal.writeln(`\r\n\x1b[31m Error: ${payload.meta.error.message}\x1b[0m`)
      }
      if (payload.state === 'exited') {
        terminal.writeln(`\r\n\x1b[2m Process exited with code ${payload.meta?.exitCode ?? 0}\x1b[0m`)
      }
    })

    const unsubView = window.cfab.events.on('session:view', (payload) => {
      if (payload.id !== sessionId) return
      if (payload.what === 'opening' || payload.what === 'size') takeSize(payload)
      if (payload.what === 'opening') setTold(null)
      // The app's own session was joined again after another view of this window had it.
      if (payload.what === 'opening' && by === 'app') void takeReplay().catch(() => {})
      if (payload.what !== 'notice' && payload.what !== 'size') setParked(payload.what === 'parked' ? payload : null)
      if (payload.what === 'ended' || payload.what === 'lost' || payload.what === 'refused') setTold(payload)
    })

    // Input typed before the attach is answered is dropped, not queued. While old output is drawn again, this is the
    // terminal answering old questions once more, which the agent would take for typed text.
    terminal.onData((data) => {
      if (isAgentLaunchModalActive() || by === null || isRepeating) return
      void window.cfab.sessions.write(sessionId, data).catch(() => {})
    })

    terminal.parser.registerOscHandler(52, (data) => {
      if (by !== 'helper') return false
      copyFromAgent(data)
      return true
    })

    terminal.textarea?.addEventListener('focus', reportFocus)
    terminal.textarea?.addEventListener('blur', reportFocus)

    /** Taken before the terminal, which would send the click to a program that uses the mouse. */
    function takeRightButton(event: MouseEvent): void {
      if (event.button !== 2) return
      event.preventDefault()
      event.stopPropagation()
      if (event.type === 'mousedown') terminal.focus()
      else setMenu({ x: event.clientX, y: event.clientY, hasSelection: terminal.hasSelection() })
    }
    container.addEventListener('mousedown', takeRightButton, true)
    container.addEventListener('contextmenu', takeRightButton, true)

    document.addEventListener('visibilitychange', tellSeen)

    const resizeObserver = new ResizeObserver(() => refit())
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
        if (!disposed && isVisibleRef.current) refit()
      })
    })

    // The first measuring needs the terminal's own first drawing.
    setTimeout(attach, 10)

    /** A dialog above keeps the focus, but the one that started this session is only gone a moment later. */
    function takeFocus(isLastTry: boolean): void {
      if (disposed) return
      if (!isDialogAbove()) terminal.focus()
      else if (!isLastTry) setTimeout(() => takeFocus(true), CLOSING_DIALOG_MS)
    }
    takeFocus(false)

    viewRef.current = {
      terminal,
      webglPolicy,
      tellSeen,
      isAgent: () => by !== null && !isShell,
      tryAgain: () => {
        void window.cfab.sessions.detach(sessionId, key).catch(() => {})
        isAsked = false
        by = null
        attach()
      }
    }

    return () => {
      disposed = true
      removeClipboardKeys()
      container.removeEventListener('mousedown', takeRightButton, true)
      container.removeEventListener('contextmenu', takeRightButton, true)
      resizeObserver.disconnect()
      document.removeEventListener('visibilitychange', tellSeen)
      cancelAnimationFrame(refitFrame)
      unsubAppearance()
      unsubData()
      unsubState()
      unsubView()
      // Detach, never end: the session outlives this view.
      if (isAsked) void window.cfab.sessions.detach(sessionId, key).catch(() => {})
      webglPolicy.dispose()
      terminal.dispose()
      viewRef.current = null
    }
  }, [sessionId])

  // A hidden view is 0px, so it is re-fitted when it becomes visible; WebGL is held only while visible.
  useEffect(() => {
    isVisibleRef.current = isVisible
    const view = viewRef.current
    if (!view) return
    view.tellSeen()
    if (isVisible) {
      view.webglPolicy.onVisible(view.terminal)
    } else {
      view.webglPolicy.onHidden()
    }
  }, [isVisible, sessionId])

  const closeMenu = useCallback(() => setMenu(null), [])

  function onTerminal(act: (view: ViewHandle) => unknown): void {
    if (viewRef.current) act(viewRef.current)
  }

  return (
    <div className="cfab-terminal-place">
      <div ref={containerRef} className="cfab-terminal-view" />
      {parked && (
        <ParkedLayer told={parked} onUseThisSize={() => void window.cfab.sessions.takeControl(sessionId).catch(() => {})} />
      )}
      {menu && (
        <ContextMenu
          x={menu.x}
          y={menu.y}
          items={[
            { label: 'Copy', disabled: !menu.hasSelection, action: () => onTerminal((view) => copySelection(view.terminal, false)) },
            { label: 'Paste', action: () => onTerminal((view) => pasteInto(view.terminal, view.isAgent())) },
            { label: 'Select all', isApart: true, action: () => onTerminal((view) => view.terminal.selectAll()) }
          ]}
          onClose={closeMenu}
        />
      )}
      {told && <ViewNotice told={told} onTryAgain={() => viewRef.current?.tryAgain()} />}
    </div>
  )
}

export default TerminalView
