// The view state lives in the Dockview params, so a `system` ref can re-point an open overview and restore
// keeps the view.
import type { IDockviewPanelProps } from 'dockview-react'
import { savedPage } from '../../../shared/backlog/backlogView'
import type { ProjectOverviewPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { ProjectOverview } from '../ProjectOverview'

export function ProjectOverviewPanel({ api, params }: IDockviewPanelProps<ProjectOverviewPanelParams>) {
  const { tab, item, proposal } = savedPage(params)
  return (
    <ProjectOverview
      projectId={params.projectId}
      tab={tab}
      onTabChange={(tab) => api.updateParameters({ tab })}
      systemSlug={params.systemSlug ?? null}
      onSystemSlugChange={(systemSlug) => api.updateParameters({ systemSlug })}
      backlogItem={item}
      onBacklogItemChange={(backlogItem) => api.updateParameters({ backlogItem })}
      backlogProposal={proposal}
      onBacklogProposalChange={(backlogProposal) => api.updateParameters({ backlogProposal })}
      onOpenEntity={openEntity}
    />
  )
}

export default ProjectOverviewPanel
