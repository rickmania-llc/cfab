import { CONNECTION_LOST, parkedText } from '../../shared/bots/botText'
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

/** Lies over the picture of a view that is too small for its session. */
export function ParkedLayer({ told, onUseThisSize }: { told: SessionViewPayload; onUseThisSize: () => void }) {
  return (
    <div className="cfab-view-parked">
      <p>{parkedText(told.cols ?? 0, told.rows ?? 0)}</p>
      <button type="button" className="cfab-terminal-exited-bar__btn" onClick={onUseThisSize}>
        Use it at this size
      </button>
    </div>
  )
}
