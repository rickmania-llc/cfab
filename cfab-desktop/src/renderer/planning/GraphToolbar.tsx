import { Maximize2, RefreshCw, ZoomIn, ZoomOut } from 'lucide-react'
import { useReactFlow } from '@xyflow/react'
import './planningGraph.css'

export interface GraphToolbarProps {
  onRelayout: () => void
}

export function GraphToolbar({ onRelayout }: GraphToolbarProps) {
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
    </div>
  )
}

export default GraphToolbar
