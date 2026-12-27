// This panel stays rendered while hidden, so the graph takes `api` to refit when it becomes visible.
import type { IDockviewPanelProps } from 'dockview-react'
import { openEntity } from '../../workbench/openEntity'
import { PlanningGraph } from '../PlanningGraph'

export function PlanningGraphPanel({ api }: IDockviewPanelProps) {
  return <PlanningGraph onOpenEntity={openEntity} panelApi={api} />
}

export default PlanningGraphPanel
