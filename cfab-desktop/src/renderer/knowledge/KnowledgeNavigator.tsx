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
