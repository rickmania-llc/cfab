// The activity feed beside the center dock. It has no close button: the RightRail's Activity toggle is the only
// way to show or hide it.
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
  // `width` stays the user's preference; only the rendered width is clamped, so widening the window restores it.
  const { width: viewportWidth } = useViewportSize()
  const fittedWidth = fitActivityWidth(width, viewportWidth)

  const sash = dragSashHandlers({
    axis: 'x',
    size: fittedWidth,
    minSize: ACTIVITY_WIDTH_MIN,
    // Bounded by what fits now. Not `Infinity`: the fit treats a non-finite size as bad and returns the default.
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
