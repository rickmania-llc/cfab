import { CheckCircle, Circle, FileText, Layers } from 'lucide-react'
import type { RDSummary } from '../../shared/types/planning'
import { EmptyState } from '../components/shared'
import { cx } from '../components/shared/classNames'
import './planning.css'
import './featureDetail.css'

export interface RDListProps {
  rds: readonly RDSummary[]
  selectedRD: string | null
  onSelectRD: (rd: string | null) => void
}

export function RDList({ rds, selectedRD, onSelectRD }: RDListProps) {
  if (rds.length === 0) {
    return <EmptyState icon={FileText} message="No RDs defined" hint="Stage a research run from the FRD toolbar above." />
  }

  const completedCount = rds.filter((rd) => rd.status === 'complete').length

  return (
    <div className="cfab-select-list">
      <h3 className="cfab-select-list__header">
        Requirements Documents ({completedCount}/{rds.length} complete)
      </h3>
      {rds.map((rd) => {
        const isComplete = rd.status === 'complete'
        const isSelected = selectedRD === rd.slug
        return (
          <button
            key={rd.slug}
            type="button"
            className={cx('cfab-select-list__row', isSelected && 'cfab-select-list__row--selected')}
            onClick={() => onSelectRD(isSelected ? null : rd.slug)}
          >
            {isComplete ? (
              <CheckCircle
                size={14}
                className="cfab-select-list__status-icon"
                style={{ color: 'var(--cfab-status-success)' }}
                aria-hidden="true"
              />
            ) : (
              <Circle
                size={14}
                className="cfab-select-list__status-icon"
                style={{ color: 'var(--cfab-status-neutral)' }}
                aria-hidden="true"
              />
            )}
            <span className="cfab-select-list__main">
              <span className="cfab-select-list__title">{rd.name}</span>
              <span className="cfab-select-list__chips">
                {rd.scope && <span className="cfab-select-list__chip cfab-select-list__chip--scope">{rd.scope}</span>}
                {rd.layer && (
                  <span className="cfab-select-list__chip cfab-select-list__chip--layer">
                    <Layers size={11} aria-hidden="true" />
                    {rd.layer}
                  </span>
                )}
              </span>
            </span>
          </button>
        )
      })}
    </div>
  )
}

export default RDList
