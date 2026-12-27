// This panel stays rendered while hidden, so the graph takes `api` to refit when it becomes visible.
import type { IDockviewPanelProps } from 'dockview-react'
import { openEntity } from '../../workbench/openEntity'
import { KnowledgeGraph } from '../KnowledgeGraph'

export function KnowledgeGraphPanel({ api }: IDockviewPanelProps) {
  return <KnowledgeGraph onOpenEntity={openEntity} panelApi={api} />
}

export default KnowledgeGraphPanel
