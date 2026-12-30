export interface SelectionBarProps {
  text: string
  onPlan: () => void
  onCheck: () => void
  onWrite: () => void
  onDismiss: () => void
  onClear: () => void
}

/** What can be done with the marked items. The filter stays above it, so that more can be found and marked. */
export function SelectionBar({ text, onPlan, onCheck, onWrite, onDismiss, onClear }: SelectionBarProps) {
  return (
    <div className="cfab-backlog-bar cfab-backlog-bar--marked" role="group" aria-label="Selected items">
      <strong role="status">{text}</strong>
      <button type="button" className="cfab-backlog-btn cfab-backlog-btn--main" onClick={onPlan}>Plan these</button>
      <button type="button" className="cfab-backlog-btn" onClick={onCheck}>Have them checked</button>
      <button type="button" className="cfab-backlog-btn" onClick={onWrite}>Write as Markdown</button>
      <button type="button" className="cfab-backlog-btn" onClick={onDismiss}>Dismiss…</button>
      <button type="button" className="cfab-backlog-btn cfab-backlog-btn--last" onClick={onClear}>Clear</button>
    </div>
  )
}
