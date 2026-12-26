// dragSash (RD d17-universe-tabs R4/R5) -- the plain pointer-event sash the
// re-homed chrome resizes itself with.
//
// D:17 pulls the activity feed and the terminal out of dockview into plain
// React, which means their edges no longer get dockview's own splitview
// sashes for free. The RD asks for exactly one behaviour in two axes: the
// activity panel's width sash "mirroring the drawer's height sash". This
// module IS that mirror -- one implementation, an `axis` flag, so the two
// surfaces cannot drift apart.
//
// Lives in its own non-component module (rather than beside either
// consumer) for the project's fast-refresh lint convention -- the same
// split D:7 made between `edgeDocks.ts` and its (since-retired) chevron
// component file.
//
// Deliberately NOT a hook and deliberately not memoized: it is a plain
// factory the caller invokes during render, so the returned handler closes
// over THAT render's live `size`/`onResize` with no ref to keep in sync
// (a render-time ref write is exactly what React 19 forbids). The DOM
// listeners it binds live for the duration of one drag and tear themselves
// down on pointerup/cancel -- nothing here is scoped to a `DockviewApi`'s
// disposable lifecycle, so `runOncePerInstance` (`strictModeGuard.ts`) is
// not the right tool either.
import type { PointerEvent as ReactPointerEvent } from 'react'

export interface DragSashOptions {
  /**
   * Which edge the sash sits on:
   * - `'x'` -- a VERTICAL sash on its panel's LEFT edge (the activity
   *   panel): dragging LEFT makes the panel wider.
   * - `'y'` -- a HORIZONTAL sash on its panel's TOP edge (the terminal
   *   drawer): dragging UP makes the drawer taller.
   * Both therefore grow as the pointer moves toward the origin, which is
   * why one `startPosition - position` expression serves both.
   */
  axis: 'x' | 'y'
  /** The panel's current size in px along `axis`. */
  size: number
  minSize: number
  maxSize: number
  /** Called with the new, clamped size on every pointer move of the drag. */
  onResize: (size: number) => void
}

export interface DragSashHandlers {
  onPointerDown: (event: ReactPointerEvent<HTMLElement>) => void
}

export function dragSashHandlers(options: DragSashOptions): DragSashHandlers {
  function onPointerDown(event: ReactPointerEvent<HTMLElement>): void {
    if (event.button !== 0) return
    const element = event.currentTarget
    const pointerId = event.pointerId
    const startPosition = options.axis === 'x' ? event.clientX : event.clientY
    const startSize = options.size

    // Text selection would otherwise latch onto whatever the pointer
    // crosses mid-drag (an xterm buffer, a Monaco editor).
    const previousUserSelect = document.body.style.userSelect
    document.body.style.userSelect = 'none'

    function handleMove(moveEvent: PointerEvent): void {
      const position = options.axis === 'x' ? moveEvent.clientX : moveEvent.clientY
      const next = startSize + (startPosition - position)
      options.onResize(Math.min(options.maxSize, Math.max(options.minSize, next)))
    }

    function handleEnd(): void {
      document.body.style.userSelect = previousUserSelect
      element.removeEventListener('pointermove', handleMove)
      element.removeEventListener('pointerup', handleEnd)
      element.removeEventListener('pointercancel', handleEnd)
      element.removeEventListener('lostpointercapture', handleEnd)
      if (element.hasPointerCapture(pointerId)) element.releasePointerCapture(pointerId)
    }

    // I-9: `userSelect` is already set, so every path out of here MUST
    // reach `handleEnd`. `setPointerCapture` throwing (an already-released
    // pointer id) used to skip the listener registration entirely and latch
    // `userSelect: none` on `document.body` for the rest of the session,
    // with nothing left bound to undo it. `lostpointercapture` covers the
    // other hole -- the element being removed mid-drag, which fires no
    // pointerup/pointercancel on it.
    try {
      // Pointer capture retargets every subsequent move/up to this element,
      // so the drag keeps working once the pointer leaves the 4px sash.
      element.setPointerCapture(pointerId)
      element.addEventListener('pointermove', handleMove)
      element.addEventListener('pointerup', handleEnd)
      element.addEventListener('pointercancel', handleEnd)
      element.addEventListener('lostpointercapture', handleEnd)
    } catch {
      handleEnd()
      return
    }
    event.preventDefault()
  }

  return { onPointerDown }
}
