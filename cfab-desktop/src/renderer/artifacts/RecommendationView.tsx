// A checker's recommendation on a human-routed item: the action, its confidence and reasoning, and the alternatives.
import { asArray, asObject, asString } from '../../shared/guards'
import './artifacts.css'

export function RecommendationView({ value }: { value: unknown }) {
  const rec = asObject(value)
  if (!rec) return null
  const alternatives = asArray(rec.alternatives)
    .map(asObject)
    .filter((alt): alt is Record<string, unknown> => alt !== null)
  const wouldChange = asString(rec.would_change)
  const missing = asString(rec.missing_information)
  const by = asString(rec.by)
  const priority = asString(rec.priority)
  return (
    <div className="cfab-recommendation">
      <div className="cfab-recommendation__head">
        Recommends <strong>{asString(rec.action) ?? '—'}</strong>
        {priority && <span className="cfab-artifact-chip">{priority}</span>}
        <span className="cfab-artifact-muted">confidence {asString(rec.confidence) ?? '—'}</span>
      </div>
      {asString(rec.why) && <p className="cfab-recommendation__text">{asString(rec.why)}</p>}
      {alternatives.length > 0 && (
        <ul className="cfab-recommendation__alternatives">
          {alternatives.map((alt, index) => (
            <li key={index}>
              <strong>{asString(alt.action) ?? '—'}</strong>: {asString(alt.means) ?? ''}
            </li>
          ))}
        </ul>
      )}
      {wouldChange && (
        <p className="cfab-recommendation__text">
          <span className="cfab-artifact-muted">Would change:</span> {wouldChange}
        </p>
      )}
      {missing && (
        <p className="cfab-recommendation__text">
          <span className="cfab-artifact-muted">Missing information:</span> {missing}
        </p>
      )}
      {by && <div className="cfab-artifact-muted">by {by}</div>}
    </div>
  )
}

export default RecommendationView
