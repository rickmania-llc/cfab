// PlanningGraphPanel (RD d11-planning-panels R3/R8) -- the Dockview
// panel-host wrapper registered at `planning-graph`, replacing D:7's
// placeholder stub. No `params` identity (a single global graph, mirroring
// `knowledge-graph`'s own precedent) -- passes the panel `api` through so
// `PlanningGraph` can wire its `renderer:'always'` re-fit
// (`ALWAYS_RENDER_PANEL_NAMES`, panelRegistry.ts).
import type { IDockviewPanelProps } from 'dockview-react'
import { openEntity } from '../../workbench/openEntity'
import { PlanningGraph } from '../PlanningGraph'

export function PlanningGraphPanel({ api }: IDockviewPanelProps) {
  return <PlanningGraph onOpenEntity={openEntity} panelApi={api} />
}

export default PlanningGraphPanel
