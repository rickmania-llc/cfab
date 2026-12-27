import { Factory } from 'lucide-react'
import type { FactoryRunRef } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import { StatusBadge } from '../components/shared'
import './featureDetail.css'

export interface LinkedRunsStripProps {
  runs: readonly FactoryRunRef[]
  onOpenEntity: (ref: EntityRef) => void
}

export function LinkedRunsStrip({ runs, onOpenEntity }: LinkedRunsStripProps) {
  if (runs.length === 0) return null

  return (
    <div className="cfab-linked-runs-strip">
      {runs.map((run) => (
        <button
          key={run.run_id}
          type="button"
          className="cfab-linked-runs-strip__chip"
          onClick={() => onOpenEntity({ entityType: 'run', ref: { run: run.run_id } })}
        >
          <Factory size={12} aria-hidden="true" />
          <span>{run.run_id}</span>
          <StatusBadge status={run.status} showIcon={false} />
        </button>
      ))}
    </div>
  )
}

export default LinkedRunsStrip
