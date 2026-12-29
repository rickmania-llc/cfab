// Pointer-drag resizing for the activity panel. A plain factory rather than a hook, so each
// render's handler closes over the current size without a ref.
import type { PointerEvent as ReactPointerEvent } from 'react'

export interface DragSashOptions {
  size: number
  minSize: number
  maxSize: number
  onResize: (size: number) => void
  /** The pointer has let go, however the drag ended. Not called for a click that moved nothing. */
  onEnd?: (size: number) => void
}

export interface DragSashHandlers {
  onPointerDown: (event: ReactPointerEvent<HTMLElement>) => void
}

/** For a sash on the panel's left edge: the panel grows to the left. */
export function dragSashHandlers(options: DragSashOptions): DragSashHandlers {
  function onPointerDown(event: ReactPointerEvent<HTMLElement>): void {
    if (event.button !== 0) return
    const element = event.currentTarget
    const pointerId = event.pointerId
    const startPosition = event.clientX
    const startSize = options.size
    let last: number | null = null

    // Stops a text selection from following the drag (into an xterm buffer or an editor).
    const previousUserSelect = document.body.style.userSelect
    document.body.style.userSelect = 'none'

    function handleMove(moveEvent: PointerEvent): void {
      const next = startSize + (startPosition - moveEvent.clientX)
      last = Math.min(options.maxSize, Math.max(options.minSize, next))
      options.onResize(last)
    }

    function handleEnd(): void {
      document.body.style.userSelect = previousUserSelect
      element.removeEventListener('pointermove', handleMove)
      element.removeEventListener('pointerup', handleEnd)
      element.removeEventListener('pointercancel', handleEnd)
      element.removeEventListener('lostpointercapture', handleEnd)
      if (element.hasPointerCapture(pointerId)) element.releasePointerCapture(pointerId)
      if (last !== null) options.onEnd?.(last)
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
