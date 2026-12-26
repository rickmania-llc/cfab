// KnowledgeGraphPanel (RD d10-knowledge-panels R7) -- the Dockview panel-
// host wrapper registered at `knowledge-graph`, replacing D:7's placeholder
// stub. No `params` identity (a single global graph, mirroring
// `agents-navigator`'s own no-identity precedent) -- passes the panel `api`
// through so `KnowledgeGraph` can wire its `renderer:'always'` re-fit
// (`ALWAYS_RENDER_PANEL_NAMES`, panelRegistry.ts).
import type { IDockviewPanelProps } from 'dockview-react'
import { openEntity } from '../../workbench/openEntity'
import { KnowledgeGraph } from '../KnowledgeGraph'

export function KnowledgeGraphPanel({ api }: IDockviewPanelProps) {
  return <KnowledgeGraph onOpenEntity={openEntity} panelApi={api} />
}

export default KnowledgeGraphPanel
