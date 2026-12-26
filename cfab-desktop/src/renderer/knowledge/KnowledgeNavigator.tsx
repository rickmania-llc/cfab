// KnowledgeNavigator (RD d10-knowledge-panels R1, panel-catalog §4.1,
// component-catalog §4.1; MOD from ProjectGrid/ProjectCard). The left-dock
// `knowledge-navigator` panel, opened by activity rail **K** (D:7). Live,
// watcher-driven (`useProjects`/`useIntegrations`, R6 -- never a poll).
// Registered directly at the `knowledge-navigator` panel-registry name (R7)
// -- no separate panel-host wrapper, mirroring D:9's own `agents-navigator`
// precedent (`PANEL_REGISTRY['agents-navigator'] = AgentsNavigator`): a
// global navigator carries no per-instance `params` identity to lift a
// host wrapper around.
import { useState } from 'react'
import { FolderTree } from 'lucide-react'
import { EmptyState, CardSkeleton } from '../components/shared'
import { useProjects, useIntegrations } from './hooks/useKnowledge'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { useTerminalSessions } from '../hooks/useTerminal'
import { NavigatorHeader } from './NavigatorHeader'
import { ProjectTree } from './ProjectTree'
import { openEntity } from '../workbench/openEntity'
import { NOT_INDEXED_PROJECT_HINT } from '../../shared/projectIndexState'
import './knowledge.css'

export function KnowledgeNavigator() {
  const [filter, setFilter] = useState('')
  const { data: projectsResponse, isLoading } = useProjects()
  const { data: integrationsResponse } = useIntegrations()
  const { capabilities } = useCliCapabilities()
  const { sessions } = useTerminalSessions()

  const projects = projectsResponse?.projects ?? []
  const integrations = integrationsResponse?.integrations ?? []

  return (
    <div className="cfab-knowledge-navigator">
      <NavigatorHeader
        filter={filter}
        onFilterChange={setFilter}
        capabilities={capabilities}
        projects={projects}
        integrations={integrations}
      />
      <div className="cfab-knowledge-navigator__body">
        {isLoading && projects.length === 0 ? (
          <CardSkeleton count={3} />
        ) : projects.length === 0 ? (
          <EmptyState
            icon={FolderTree}
            message="No projects found"
            hint={NOT_INDEXED_PROJECT_HINT}
          />
        ) : (
          <ProjectTree
            projects={projects}
            integrations={integrations}
            sessions={sessions}
            capabilities={capabilities}
            filter={filter}
            onOpenEntity={openEntity}
          />
        )}
      </div>
    </div>
  )
}

export default KnowledgeNavigator
