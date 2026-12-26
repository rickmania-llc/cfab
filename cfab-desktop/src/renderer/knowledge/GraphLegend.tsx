// GraphLegend (RD d10-knowledge-panels R5, overlay bottom-left, PORT). A
// node-status key plus one row per integration type present in the graph,
// drawn from the same color/label source as the edges (`integrationTypes.ts`).
import { statusConfig } from '../components/shared/StatusBadge'
import { integrationTypeMeta, MIXED_EDGE_COLOR } from './integrationTypes'
import './knowledgeGraph.css'

const LEGEND_STATUSES = ['complete', 'indexing', 'pending', 'failed'] as const

export interface GraphLegendProps {
  edgeTypes: readonly string[]
  /** True when at least one drawn edge bundles integrations of different types -- the "Mixed types" row appears only when it can actually be seen. */
  hasMixedEdges: boolean
}

export function GraphLegend({ edgeTypes, hasMixedEdges }: GraphLegendProps) {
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
      {edgeTypes.length > 0 && (
        <div className="cfab-graph-legend__edges">
          {edgeTypes.map((type) => {
            const meta = integrationTypeMeta(type)
            return (
              <div key={type} className="cfab-graph-legend__row">
                <span
                  className="cfab-graph-legend__edge-sample"
                  style={{ background: meta.colorVar }}
                  aria-hidden="true"
                />
                <span>{meta.label}</span>
              </div>
            )
          })}
          {hasMixedEdges && (
            <div className="cfab-graph-legend__row">
              <span
                className="cfab-graph-legend__edge-sample"
                style={{ background: MIXED_EDGE_COLOR }}
                aria-hidden="true"
              />
              <span>Mixed types</span>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default GraphLegend
