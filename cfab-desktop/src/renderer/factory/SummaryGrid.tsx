// SummaryGrid (RD d12-factory-panels R2 -- lifted from SOURCE
// `RunDetailPane.tsx` L330-362). Stat cards: Status / Duration / Total Cost /
// Requirements Completed x/y (D:8 `ProgressBadge`, from the ABSOLUTE
// `requirements_completed`/`requirements_total`, R3).
import { Clock, DollarSign } from 'lucide-react'
import { ProgressBadge, StatusBadge } from '../components/shared'
import './runMonitor.css'

export interface SummaryGridProps {
  status: string
  elapsedLabel: string
  totalCostUsd: number | undefined
  requirementsCompleted: number | undefined
  requirementsTotal: number | undefined
}

export function SummaryGrid({ status, elapsedLabel, totalCostUsd, requirementsCompleted, requirementsTotal }: SummaryGridProps) {
  return (
    <div className="cfab-summary-grid">
      <div className="cfab-summary-grid__card">
        <p className="cfab-summary-grid__label">Status</p>
        <StatusBadge status={status} />
      </div>

      <div className="cfab-summary-grid__card">
        <p className="cfab-summary-grid__label">Duration</p>
        <p className="cfab-summary-grid__value">
          <Clock size={14} className="cfab-summary-grid__value-icon" />
          {elapsedLabel}
        </p>
      </div>

      <div className="cfab-summary-grid__card">
        <p className="cfab-summary-grid__label">Total Cost</p>
        <p className="cfab-summary-grid__value">
          <DollarSign size={14} className="cfab-summary-grid__value-icon" />
          {totalCostUsd != null ? `$${totalCostUsd.toFixed(2)}` : 'N/A'}
        </p>
      </div>

      <div className="cfab-summary-grid__card">
        <p className="cfab-summary-grid__label">Requirements Completed</p>
        <ProgressBadge current={requirementsCompleted ?? 0} total={requirementsTotal ?? 0} />
      </div>
    </div>
  )
}

export default SummaryGrid
