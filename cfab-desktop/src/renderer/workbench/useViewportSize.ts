// useViewportSize (D:17 triage, QC W-2) -- the window-resize half of the
// plain-chrome geometry invariant.
//
// Before D:17 the activity feed and the terminal lived in dockview EDGE
// GROUPS, where `Splitview.layout` re-clamps every panel against the
// container on every resize through dockview's own `ResizeObserver`. Both
// surfaces are plain chrome now, and nothing in the renderer listened for
// `resize` at all -- `MIN_REMAINING_WIDTH`/`MIN_REMAINING_HEIGHT` existed
// only inside the pointermove closure, so they held during a drag and at no
// other moment. There is also no `minWidth`/`minHeight` on the
// BrowserWindow (`WindowManager.ts`, default 1280x800), so the viewport can
// legitimately shrink below any size the user previously dragged to.
//
// -- Fit at consumption, never write back --
// This hook only REPORTS the viewport. The fitting is done by
// `fitActivityWidth`/`fitDrawerHeight` where the size is consumed, and the
// stored value stays the user's preference. An earlier revision of this fix
// re-clamped into the stores on resize instead; because `useLayoutAutoSave`
// subscribes to exactly those fields, every transient window shrink then
// persisted a smaller size permanently, and growing the window back could
// not recover it. Keep the store preference-shaped: if you find yourself
// wanting a setter call in a resize handler here, that is the bug coming
// back.
//
// Kept in a non-component module for the project's fast-refresh lint
// convention, the same split `dragSash.ts` documents for itself.
import { useEffect, useState } from 'react'

export interface ViewportSize {
  width: number
  height: number
}

/**
 * The live inner viewport box, re-read on every `resize`. Consumers fit
 * their persisted size against it during render, so the bound tracks the
 * window instead of freezing at last-render time.
 *
 * State is only replaced when a dimension actually CHANGED: `resize` fires
 * for events that move the window without resizing it, and a fresh object
 * every time would defeat React's `Object.is` bail-out and re-render the
 * subtree at pointer rate through a whole window drag.
 */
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
    // The viewport can change between the initial `useState` read and this
    // effect running (a restored-maximized window settling its size).
    handleResize()
    return () => window.removeEventListener('resize', handleResize)
  }, [])

  return size
}
