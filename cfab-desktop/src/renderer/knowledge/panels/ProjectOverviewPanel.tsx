// ProjectOverviewPanel (RD d10-knowledge-panels R7) -- the Dockview panel-
// host wrapper registered at the `project-overview` panel-registry name.
// `params.projectId` is identity-only (D:7 rule); `params.tab`/
// `params.systemSlug` are the panel-local view state, and the Dockview
// params ARE the single source of truth for them (stateless write-through
// via `api.updateParameters`, the planning-panel convention) -- so a
// `system` EntityRef re-points an already-open overview via `openDocument`'s
// `navigate` merge, and the view restores on reopen/perspective-restore.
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
