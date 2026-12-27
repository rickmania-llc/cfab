// Shown when no center tab is open, so the empty area does not read as a black void.
import './chrome.css'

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
