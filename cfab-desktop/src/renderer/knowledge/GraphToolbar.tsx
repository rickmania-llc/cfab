// GraphToolbar (RD d10-knowledge-panels R5, overlay top-right, PORT). Zoom
// in/out/fit, layout re-run, edge-type filter toggles.
import { Maximize2, RefreshCw, ZoomIn, ZoomOut } from 'lucide-react'
import { useReactFlow } from '@xyflow/react'
import { integrationTypeMeta } from './integrationTypes'
import './knowledgeGraph.css'

export interface GraphToolbarProps {
  edgeTypes: readonly string[]
  hiddenEdgeTypes: ReadonlySet<string>
  onToggleEdgeType: (type: string) => void
  onRelayout: () => void
}

export function GraphToolbar({ edgeTypes, hiddenEdgeTypes, onToggleEdgeType, onRelayout }: GraphToolbarProps) {
  const { zoomIn, zoomOut, fitView } = useReactFlow()

  return (
    <div className="cfab-graph-toolbar">
      <div className="cfab-graph-toolbar__row">
        <button type="button" title="Zoom in" aria-label="Zoom in" onClick={() => void zoomIn()}>
          <ZoomIn size={14} />
        </button>
        <button type="button" title="Zoom out" aria-label="Zoom out" onClick={() => void zoomOut()}>
          <ZoomOut size={14} />
        </button>
        <button type="button" title="Fit view" aria-label="Fit view" onClick={() => void fitView()}>
          <Maximize2 size={14} />
        </button>
        <button type="button" title="Re-run layout" aria-label="Re-run layout" onClick={onRelayout}>
          <RefreshCw size={14} />
        </button>
      </div>
      {edgeTypes.length > 0 && (
        <div className="cfab-graph-toolbar__edge-filters">
          {edgeTypes.map((type) => (
            <label key={type} className="cfab-graph-toolbar__edge-filter">
              <input type="checkbox" checked={!hiddenEdgeTypes.has(type)} onChange={() => onToggleEdgeType(type)} />
              <span>{integrationTypeMeta(type).label}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  )
}

export default GraphToolbar
