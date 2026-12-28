import type { EpicSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import type { SessionInfo } from '../../shared/ipc'
import type { EpicRoadmapSummary } from '../../shared/roadmap/roadmapSummary'
import { CardSkeleton, EmptyState } from '../components/shared'
import { ClipboardList } from 'lucide-react'
import { runningCountByEpic } from './planningSessions'
import { sortEpics } from './sortEpics'
import { EpicCard } from './EpicCard'
import './planningBoard.css'

export interface EpicListProps {
  epics: readonly EpicSummary[]
  sessions: readonly SessionInfo[]
  roadmapSummaries: ReadonlyMap<string, EpicRoadmapSummary>
  isLoading: boolean
  onOpenEntity: (ref: EntityRef) => void
  onExport: (epic: EpicSummary) => void
  canExport: boolean
}

export function EpicList({ epics, sessions, roadmapSummaries, isLoading, onOpenEntity, onExport, canExport }: EpicListProps) {
  if (isLoading && epics.length === 0) {
    return <CardSkeleton count={6} />
  }

  if (epics.length === 0) {
    return <EmptyState icon={ClipboardList} message="No epics found" hint="Create one with the /cfab-planner command." />
  }

  const sorted = sortEpics(epics, runningCountByEpic(sessions))

  return (
    <div className="cfab-epic-list">
      {sorted.map((epic) => (
        <EpicCard
          key={epic.slug}
          epic={epic}
          roadmapSummary={roadmapSummaries.get(epic.slug) ?? null}
          onOpenEntity={onOpenEntity}
          onExport={onExport}
          canExport={canExport}
        />
      ))}
    </div>
  )
}

export default EpicList
