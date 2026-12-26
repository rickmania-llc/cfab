// A recorded run's review state: its latest sign-off, or whether it still awaits review.
import { reviewStateLabel, type ReviewState } from '../../../shared/reviewState'
import { cx } from './classNames'

const OUTCOME_TONES: Record<string, string> = {
  approved: 'success',
  'changes-requested': 'warning',
  blocked: 'error'
}

function tone(state: ReviewState): string {
  switch (state.kind) {
    case 'signed-off':
      return Object.hasOwn(OUTCOME_TONES, state.outcome) ? OUTCOME_TONES[state.outcome] : 'neutral'
    case 'awaiting-review':
      return 'waiting'
    default:
      return 'muted'
  }
}

export function ReviewBadge({ state, className }: { state: ReviewState; className?: string }) {
  const title = state.kind === 'signed-off' && state.signedAt ? `Signed off ${state.signedAt}` : undefined
  return (
    <span className={cx('cfab-mini-badge', `cfab-mini-badge--${tone(state)}`, className)} title={title}>
      {reviewStateLabel(state)}
    </span>
  )
}

export default ReviewBadge
