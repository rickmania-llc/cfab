// The selected run's review: the latest sign-off with its note and waivers, then the earlier sign-offs.
import type { FactoryRunRef, SignOff } from '../../shared/types/planning'
import { hasReviewFields, latestSignOff, reviewStateOf } from '../../shared/reviewState'
import { ReviewBadge } from '../components/shared'
import './featureDetail.css'

function formatTime(iso: string | null): string {
  if (!iso) return 'unknown time'
  const time = Date.parse(iso)
  return Number.isNaN(time) ? iso : new Date(time).toLocaleString()
}

function SignOffDetails({ signOff }: { signOff: SignOff }) {
  return (
    <>
      {signOff.note && <p className="cfab-review-block__note">{signOff.note}</p>}
      {signOff.waivers.length > 0 && (
        <ul className="cfab-review-block__waivers">
          {signOff.waivers.map((waiver) => (
            <li key={waiver.case}>
              <code>{waiver.case}</code>: {waiver.note}
            </li>
          ))}
        </ul>
      )}
      {signOff.run_waiver && (
        <p className="cfab-review-block__note">
          <span className="cfab-review-block__muted">Run waiver:</span> {signOff.run_waiver}
        </p>
      )}
    </>
  )
}

export function ReviewBlock({ entry }: { entry: FactoryRunRef }) {
  if (!hasReviewFields(entry)) return null
  const latest = latestSignOff(entry)
  const history = (entry.sign_off_history ?? []).filter((signOff): signOff is SignOff => signOff !== null)
  return (
    <section className="cfab-review-block">
      <div className="cfab-review-block__head">
        <span className="cfab-review-block__title">Review</span>
        <ReviewBadge state={reviewStateOf(entry)} />
        {latest && (
          <span className="cfab-review-block__muted">
            {formatTime(latest.signed_at)}
            {latest.by ? ` by ${latest.by}` : ''}
          </span>
        )}
      </div>
      {latest && <SignOffDetails signOff={latest} />}
      {history.length > 1 && (
        <ol className="cfab-review-block__history">
          {history.map((signOff, index) => (
            <li key={index}>
              <ReviewBadge state={{ kind: 'signed-off', outcome: signOff.outcome, signedAt: signOff.signed_at }} />{' '}
              <span className="cfab-review-block__muted">
                {formatTime(signOff.signed_at)}
                {signOff.by ? ` by ${signOff.by}` : ''}
                {index === history.length - 1 ? ' · current' : ''}
              </span>
              {signOff.note && <span> — {signOff.note}</span>}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

export default ReviewBlock
