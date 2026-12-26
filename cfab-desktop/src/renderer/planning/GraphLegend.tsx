// GraphLegend (RD d11-planning-panels R3, overlay bottom-left; PORT of the
// knowledge-graph chrome pattern). The status-color key + the one edge kind
// (quest -> feature dependency).
import { statusConfig } from '../components/shared/StatusBadge'
import './planningGraph.css'

const LEGEND_STATUSES = ['active', 'complete', 'archived', 'pending', 'researching', 'executed', 'dev_frd'] as const

export function GraphLegend() {
  return (
    <div className="cfab-graph-legend">
      <div className="cfab-graph-legend__title">Legend</div>
      {LEGEND_STATUSES.map((status) => {
        const config = statusConfig[status]
        if (!config) return null
        return (
          <div key={status} className="cfab-graph-legend__row">
            <span className="cfab-graph-legend__dot" style={{ background: config.color }} aria-hidden="true" />
            <span>{config.label}</span>
          </div>
        )
      })}
      <div className="cfab-graph-legend__row cfab-graph-legend__row--edge">
        <span className="cfab-graph-legend__edge-sample" aria-hidden="true" />
        <span>Quest → Feature</span>
      </div>
    </div>
  )
}

export default GraphLegend
