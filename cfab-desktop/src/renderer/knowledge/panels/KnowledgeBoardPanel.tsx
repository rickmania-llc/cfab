// KnowledgeBoardPanel -- the Dockview panel-host wrapper registered at
// `knowledge-board` (the web-parity Knowledge cards overview; singleton,
// mirroring `PlanningBoardPanel`'s convention). No params identity; `api`
// rides along so the board's in-place Graph view can refit on
// panel-visibility regain, same as the standalone `knowledge-graph` panel.
import type { IDockviewPanelProps } from 'dockview-react'
import { openEntity } from '../../workbench/openEntity'
import { KnowledgeBoard } from '../KnowledgeBoard'

export function KnowledgeBoardPanel({ api }: IDockviewPanelProps) {
  return <KnowledgeBoard panelApi={api} onOpenEntity={openEntity} />
}

export default KnowledgeBoardPanel
