// `tab` and `systemSlug` live in the Dockview params, so a `system` ref can re-point an open overview and restore
// keeps the view.
import type { IDockviewPanelProps } from 'dockview-react'
import type { ProjectOverviewPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { ProjectOverview } from '../ProjectOverview'

export function ProjectOverviewPanel({ api, params }: IDockviewPanelProps<ProjectOverviewPanelParams>) {
  return (
    <ProjectOverview
      projectId={params.projectId}
      tab={params.tab ?? 'overview'}
      onTabChange={(tab) => api.updateParameters({ tab })}
      systemSlug={params.systemSlug ?? null}
      onSystemSlugChange={(systemSlug) => api.updateParameters({ systemSlug })}
      onOpenEntity={openEntity}
    />
  )
}

export default ProjectOverviewPanel
