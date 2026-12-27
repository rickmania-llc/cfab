import { FileQuestion } from 'lucide-react'
import type { EpicSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import type { SessionInfo } from '../../shared/ipc'
import type { VerbCapabilityMap } from '../../shared/types/cli'
import type { RoadmapListEntry } from '../../shared/types/roadmap'
import { EmptyState } from '../components/shared'
import { EpicRow } from './EpicRow'
import './planning.css'

export interface PlanningTreeProps {
  epics: readonly EpicSummary[]
  sessions: readonly SessionInfo[]
  capabilities: VerbCapabilityMap | null
  roadmapsByEpic: ReadonlyMap<string, RoadmapListEntry[]>
  roadmapsAvailable: boolean
  filter: string
  onOpenEntity: (ref: EntityRef) => void
}

export function PlanningTree({ epics, sessions, capabilities, roadmapsByEpic, roadmapsAvailable, filter, onOpenEntity }: PlanningTreeProps) {
  const query = filter.trim().toLowerCase()
  const filtered = query
    ? epics.filter((epic) => epic.name.toLowerCase().includes(query) || epic.slug.toLowerCase().includes(query))
    : epics

  if (filtered.length === 0) {
    return <EmptyState icon={FileQuestion} message="No matches" hint="Try a different filter." />
  }

  return (
    <div className="cfab-planning-tree">
      {filtered.map((epic) => (
        <EpicRow
          key={epic.slug}
          epic={epic}
          sessions={sessions}
          capabilities={capabilities}
          roadmaps={roadmapsByEpic.get(epic.slug) ?? []}
          roadmapsAvailable={roadmapsAvailable}
          onOpenEntity={onOpenEntity}
        />
      ))}
    </div>
  )
}

export default PlanningTree
