// The Dockview watermark (RD d7-workbench-shell R1 shell affordance) --
// rendered in the center grid when it holds no document panel (the user
// closed every center tab). Without it the empty center is an unexplained
// black void (a UX-review finding); this reads the empty state as
// intentional and tells the user how to fill it.
import './chrome.css'

// Zero-arg is assignable to Dockview's `FunctionComponent<IWatermarkPanelProps>`
// (a component may ignore its props) -- avoids an unused-parameter lint.
export function EmptyWatermark() {
  return (
    <div className="cfab-empty-watermark">
      <div className="cfab-empty-watermark__body">
        <p className="cfab-empty-watermark__title">No document open</p>
        <p className="cfab-empty-watermark__hint">
          Select an epic, quest, feature, or file from a navigator to open it here.
        </p>
      </div>
    </div>
  )
}

export default EmptyWatermark
