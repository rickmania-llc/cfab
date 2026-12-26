import type { IDockviewPanelProps } from 'dockview-react'
import type { RoadmapDetailPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { RoadmapDetail } from '../roadmap/RoadmapDetail'

/** The panel params are the single source of truth for the roadmap's view state, so it restores on reopen. */
export function RoadmapDetailPanel({ api, params }: IDockviewPanelProps<RoadmapDetailPanelParams>) {
  return (
    <RoadmapDetail
      epicSlug={params.epic}
      slug={params.roadmap}
      viewState={params}
      onViewStateChange={(patch) => api.updateParameters(patch)}
      onOpenEntity={openEntity}
    />
  )
}

export default RoadmapDetailPanel
