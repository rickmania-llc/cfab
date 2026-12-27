// `api` is passed on so the board's graph view can refit when the panel becomes visible again.
import type { IDockviewPanelProps } from 'dockview-react'
import { openEntity } from '../../workbench/openEntity'
import { KnowledgeBoard } from '../KnowledgeBoard'

export function KnowledgeBoardPanel({ api }: IDockviewPanelProps) {
  return <KnowledgeBoard panelApi={api} onOpenEntity={openEntity} />
}

export default KnowledgeBoardPanel
