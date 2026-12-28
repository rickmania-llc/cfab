import { CONNECTION_LOST } from '../../shared/bots/botText'
import type { SessionViewPayload } from '../../shared/ipc'

export interface ViewNoticeProps {
  told: SessionViewPayload
  onTryAgain: () => void
}

/** The line below the last picture of a view that shows nothing new any more. */
export function ViewNotice({ told, onTryAgain }: ViewNoticeProps) {
  return (
    <div className="cfab-view-notice" role="status">
      <span className="cfab-view-notice__text">{told.text || CONNECTION_LOST}</span>
      {told.what === 'lost' && (
        <button type="button" className="cfab-terminal-exited-bar__btn" onClick={onTryAgain}>
          Try again
        </button>
      )}
    </div>
  )
}
