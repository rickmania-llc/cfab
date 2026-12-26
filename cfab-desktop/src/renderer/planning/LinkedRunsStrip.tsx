// LinkedRunsStrip (RD d11-planning-panels R6, WIRED by d12-factory-panels
// R7 -- the D:11<->D:12 producer/consumer seam). A slim row of chips for
// the factory runs that executed this feature (`Feature.factory_runs:
// FactoryRunRef[]`); a click jumps to the D:12 `run-monitor` tab via the
// new `run` `EntityRef` (`shared/entity.ts`) -- every chip shipped
// disabled-with-tooltip until this feature added that discriminant; now
// wired through the shared `onOpenEntity` dispatcher like every other
// cross-link this panel renders.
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
