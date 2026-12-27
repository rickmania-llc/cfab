// The window has no minimum size, so plain-chrome panels must fit their stored size to it on every render.
// This hook only reports the size. Writing a clamped size back to a store would be auto-saved, and one brief
// shrink of the window would lose the user's chosen size for good.
import { useEffect, useState } from 'react'

export interface ViewportSize {
  width: number
  height: number
}

/** State changes only when a dimension does, so a `resize` that changes neither does not re-render. */
export function useViewportSize(): ViewportSize {
  const [size, setSize] = useState<ViewportSize>(() => ({
    width: window.innerWidth,
    height: window.innerHeight
  }))

  useEffect(() => {
    function handleResize(): void {
      setSize((previous) =>
        previous.width === window.innerWidth && previous.height === window.innerHeight
          ? previous
          : { width: window.innerWidth, height: window.innerHeight }
      )
    }
    window.addEventListener('resize', handleResize)
    // The size may have changed since the initial read (a maximized window settling).
    handleResize()
    return () => window.removeEventListener('resize', handleResize)
  }, [])

  return size
}
