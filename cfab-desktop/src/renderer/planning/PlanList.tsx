import { BookOpen, CheckCircle, Circle, ListChecks } from 'lucide-react'
import type { PlanSummary } from '../../shared/types/planning'
import { EmptyState } from '../components/shared'
import { cx } from '../components/shared/classNames'
import './planning.css'
import './featureDetail.css'

export interface PlanListProps {
  plans: readonly PlanSummary[]
  selectedPlan: string | null
  onSelectPlan: (plan: string | null) => void
}

export function PlanList({ plans, selectedPlan, onSelectPlan }: PlanListProps) {
  if (plans.length === 0) {
    return <EmptyState icon={ListChecks} message="No plans defined" hint="Stage a research run from the FRD toolbar above." />
  }

  const completedCount = plans.filter((plan) => plan.status === 'complete').length

  return (
    <div className="cfab-select-list">
      <h3 className="cfab-select-list__header">
        Implementation Plans ({completedCount}/{plans.length} complete)
      </h3>
      {plans.map((plan) => {
        const isComplete = plan.status === 'complete'
        const isSelected = selectedPlan === plan.slug
        return (
          <button
            key={plan.slug}
            type="button"
            className={cx('cfab-select-list__row', isSelected && 'cfab-select-list__row--selected')}
            onClick={() => onSelectPlan(isSelected ? null : plan.slug)}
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
              <span className="cfab-select-list__title">{plan.name}</span>
              <span className="cfab-select-list__chips">
                {plan.rd_slug && <span className="cfab-select-list__from">From: {plan.rd_slug}</span>}
                {plan.stories > 0 && (
                  <span className="cfab-select-list__chip cfab-select-list__chip--stories">
                    <BookOpen size={11} aria-hidden="true" />
                    {plan.stories} stories
                  </span>
                )}
                {plan.executed && <span className="cfab-select-list__chip cfab-select-list__chip--executed">Executed</span>}
              </span>
            </span>
          </button>
        )
      })}
    </div>
  )
}

export default PlanList
