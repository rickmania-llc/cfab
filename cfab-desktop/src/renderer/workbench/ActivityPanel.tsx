// ActivityPanel (RD d17-universe-tabs R4) -- the plain-chrome host the
// activity feed re-homes into when the right edge dock is retired.
//
// This is a RE-HOME, not a rewrite: it renders D:14's `ActivityFeed`
// unchanged, with its own `feedStore`/topic plumbing untouched. Only the
// host moves -- from a dockview panel body to this element, which sits
// between the center dock and the permanent `RightRail`.
//
// **No close affordance exists here, ever** (RD R4). The panel's contents
// are permanent; the rail's Activity toggle is the ONLY affordance that
// shows or hides it. Do not add an X, a chevron, or a context-menu "Close"
// -- collapsing IS the toggle, and the retired dock's chevron is on this
// feature's retirement list precisely because it duplicated it.
import type { FC } from 'react'
import { ActivityFeed } from '../ambient/ActivityFeed'
import { dragSashHandlers } from './dragSash'
import {
  ACTIVITY_WIDTH_MAX,
  ACTIVITY_WIDTH_MIN,
  fitActivityWidth,
  useWorkbenchStore
} from './workbenchStore'
import { useViewportSize } from './useViewportSize'
import './chrome.css'

export const ActivityPanel: FC = () => {
  const expanded = useWorkbenchStore((state) => state.activityExpanded)
  const width = useWorkbenchStore((state) => state.activityWidth)
  const setWidth = useWorkbenchStore((state) => state.setActivityWidth)
  // Re-renders on window resize, so the fit below is computed against the
  // CURRENT viewport (QC W-2). `width` is the user's PREFERENCE and is
  // never rewritten from here; `fittedWidth` is what this render actually
  // uses, so a narrow window squeezes the panel temporarily and widening it
  // again restores the preferred size.
  const { width: viewportWidth } = useViewportSize()
  const fittedWidth = fitActivityWidth(width, viewportWidth)

  const sash = dragSashHandlers({
    axis: 'x',
    size: fittedWidth,
    minSize: ACTIVITY_WIDTH_MIN,
    // Dragging is bounded by what currently fits, so a drag can never
    // author a width the viewport cannot honour. Passing the absolute max
    // (not `Infinity`, which is the helper's non-finite sentinel) makes
    // this resolve to the viewport ceiling.
    maxSize: fitActivityWidth(ACTIVITY_WIDTH_MAX, viewportWidth),
    onResize: setWidth
  })

  if (!expanded) return null

  return (
    <div className="cfab-activity-panel" style={{ width: fittedWidth }}>
      <div
        className="cfab-activity-panel__sash"
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize activity panel"
        onPointerDown={sash.onPointerDown}
      />
      <div className="cfab-activity-panel__body">
        <ActivityFeed />
      </div>
    </div>
  )
}

export default ActivityPanel
