// Pointer-drag resizing for the activity panel and the terminal drawer. A plain factory rather than a hook, so each
// render's handler closes over the current size without a ref.
import type { PointerEvent as ReactPointerEvent } from 'react'

export interface DragSashOptions {
  /** `x` is a sash on the panel's left edge, `y` on its top edge. Either way the panel grows toward the origin. */
  axis: 'x' | 'y'
  size: number
  minSize: number
  maxSize: number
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

    // Stops a text selection from following the drag (into an xterm buffer or an editor).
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

    // `userSelect` is already set, so every path must reach `handleEnd`: `setPointerCapture` can throw, and removing
    // the element mid-drag fires only `lostpointercapture`.
    try {
      // Capture keeps the drag alive once the pointer leaves the thin sash.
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
