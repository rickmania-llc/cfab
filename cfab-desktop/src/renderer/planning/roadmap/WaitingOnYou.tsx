import { useState } from 'react'
import { Flag, MessageSquare } from 'lucide-react'
import type { RoadmapView } from '../../../shared/types/roadmap'
import { sortAsks } from '../../../shared/roadmap/roadmapTable'
import { RelativeDate } from './RelativeDate'
import { useRoadmapLaunch } from './useRoadmapLaunch'
import './roadmap.css'

export interface WaitingOnYouProps {
  epicSlug: string
  slug: string
  view: RoadmapView
  onNavigate: (id: string) => void
}

export function WaitingOnYou({ epicSlug, slug, view, onNavigate }: WaitingOnYouProps) {
  const [showAnswered, setShowAnswered] = useState(false)
  const launch = useRoadmapLaunch()
  const { open, closed } = sortAsks(view.asks)
  const known = new Set(view.items.map((item) => item.id))

  return (
    <section className="cfab-roadmap-waiting" aria-label="Waiting on you">
      <h3>
        <Flag size={13} aria-hidden="true" /> Waiting on you
      </h3>
      {open.length === 0 ? (
        <p className="cfab-roadmap-muted">Nothing waiting on you</p>
      ) : (
        <ul className="cfab-roadmap-waiting__list">
          {open.map((ask) => (
            <li key={ask.id} className="cfab-roadmap-waiting__ask">
              <div className="cfab-roadmap-waiting__head">
                <strong>{ask.id}</strong> <span>{ask.title}</span>
                <RelativeDate at={ask.opened_at} className="cfab-roadmap-muted" />
              </div>
              {ask.recommendation && <div>Recommended: {ask.recommendation}</div>}
              {ask.detail && (
                <details>
                  <summary>Detail</summary>
                  <p>{ask.detail}</p>
                </details>
              )}
              <div className="cfab-roadmap-waiting__items">
                {ask.items.map((id) =>
                  known.has(id) ? (
                    <button key={id} type="button" className="cfab-roadmap-chip" onClick={() => onNavigate(id)}>
                      {id}
                    </button>
                  ) : (
                    <span key={id} className="cfab-roadmap-muted">{id}</span>
                  )
                )}
                <button
                  type="button"
                  className="cfab-roadmap-card__button"
                  onClick={() => launch({ kind: 'discuss', epic: epicSlug, slug, ask: ask.id })}
                >
                  <MessageSquare size={12} aria-hidden="true" /> Discuss
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {closed.length > 0 && (
        <>
          <button type="button" className="cfab-roadmap-link" aria-expanded={showAnswered} onClick={() => setShowAnswered((value) => !value)}>
            {showAnswered ? 'Hide answered' : `Show answered (${closed.length})`}
          </button>
          {showAnswered && (
            <ul className="cfab-roadmap-waiting__list">
              {closed.map((ask) => (
                <li key={ask.id} className="cfab-roadmap-waiting__ask cfab-roadmap-waiting__ask--closed">
                  <div className="cfab-roadmap-waiting__head">
                    <strong>{ask.id}</strong> <span>{ask.title}</span> <span className="cfab-roadmap-muted">{ask.status}</span>
                  </div>
                  {ask.answer && <div>{ask.answer}</div>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  )
}

export default WaitingOnYou
