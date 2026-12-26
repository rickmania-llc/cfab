// ProjectTree (RD d10-knowledge-panels R1) -- the three-level tree
// (NavigatorHeader's SearchField filters this list; ProjectRow owns the
// Level 2/3 expansion). Filters by project name/id only: each row's
// components/systems are fetched lazily on expand (`ProjectRow`'s own
// `useProject` call), so a deeper full-text match over nested entries would
// require eagerly fetching every project's detail up front -- exactly the
// "reads direct... panels never poll" discipline this feature otherwise
// avoids paying for rows the user never expands. Documented narrowing, not
// a silent omission.
import { FileQuestion } from 'lucide-react'
import type { Integration, ProjectSummary } from '../../shared/types/knowledge'
import type { EntityRef } from '../../shared/entity'
import type { SessionInfo } from '../../shared/ipc'
import type { VerbCapabilityMap } from '../../shared/types/cli'
import { EmptyState } from '../components/shared'
import { ProjectRow } from './ProjectRow'
import './knowledge.css'

export interface ProjectTreeProps {
  projects: readonly ProjectSummary[]
  integrations: readonly Integration[]
  sessions: readonly SessionInfo[]
  capabilities: VerbCapabilityMap | null
  filter: string
  onOpenEntity: (ref: EntityRef) => void
}

export function ProjectTree({ projects, integrations, sessions, capabilities, filter, onOpenEntity }: ProjectTreeProps) {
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
          sessions={sessions}
          capabilities={capabilities}
          onOpenEntity={onOpenEntity}
        />
      ))}
    </div>
  )
}

export default ProjectTree
