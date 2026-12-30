// The filter matches a project's name and id, not the systems or integrations under it.
import { FileQuestion } from 'lucide-react'
import type { Integration, ProjectSummary } from '../../shared/types/knowledge'
import type { EntityRef } from '../../shared/entity'
import type { VerbCapabilityMap } from '../../shared/types/cli'
import { EmptyState } from '../components/shared'
import { useBacklogCounts } from '../backlog/useBacklog'
import { ProjectRow } from './ProjectRow'
import './knowledge.css'

export interface ProjectTreeProps {
  projects: readonly ProjectSummary[]
  integrations: readonly Integration[]
  capabilities: VerbCapabilityMap | null
  filter: string
  onOpenEntity: (ref: EntityRef) => void
}

export function ProjectTree({ projects, integrations, capabilities, filter, onOpenEntity }: ProjectTreeProps) {
  const { data: backlogs } = useBacklogCounts()
  const query = filter.trim().toLowerCase()
  const filtered = query
    ? projects.filter(
        (project) => project.display_name.toLowerCase().includes(query) || project.id.toLowerCase().includes(query)
      )
    : projects

  if (filtered.length === 0) {
    return <EmptyState icon={FileQuestion} message="No matches" hint="Try a different filter." />
  }

  return (
    <div className="cfab-project-tree">
      {filtered.map((project) => (
        <ProjectRow
          key={project.id}
          project={project}
          integrations={integrations}
          capabilities={capabilities}
          backlog={backlogs?.find((counts) => counts.project_id === project.id)}
          onOpenEntity={onOpenEntity}
        />
      ))}
    </div>
  )
}

export default ProjectTree
