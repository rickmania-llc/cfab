// PlanningBoardPanel (RD d11-planning-panels R2/R8) -- the Dockview
// panel-host wrapper registered at `planning-board`, replacing D:7's
// placeholder stub. `params.epicFilter` is identity-only (D:7 rule);
// `PlanningBoard` owns its own data-fetch.
import type { IDockviewPanelProps } from 'dockview-react'
import type { PlanningBoardPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { PlanningBoard } from '../PlanningBoard'

export function PlanningBoardPanel({ params, api }: IDockviewPanelProps<PlanningBoardPanelParams>) {
  // `api` rides along so the board's in-place Graph view can refit on
  // panel-visibility regain, same as the standalone `planning-graph` panel.
  return <PlanningBoard epicFilter={params.epicFilter} panelApi={api} onOpenEntity={openEntity} />
}

export default PlanningBoardPanel
