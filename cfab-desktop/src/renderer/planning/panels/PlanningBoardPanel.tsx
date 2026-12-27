import type { IDockviewPanelProps } from 'dockview-react'
import type { PlanningBoardPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { PlanningBoard } from '../PlanningBoard'

export function PlanningBoardPanel({ params, api }: IDockviewPanelProps<PlanningBoardPanelParams>) {
  // `api` is passed on so the board's graph view can refit when the panel becomes visible again.
  return <PlanningBoard epicFilter={params.epicFilter} panelApi={api} onOpenEntity={openEntity} />
}

export default PlanningBoardPanel
