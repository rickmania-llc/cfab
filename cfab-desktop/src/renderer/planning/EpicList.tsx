// EpicList (RD d11-planning-panels R2 -- PORT, the board's card container).
// Builds `runningCountByEpic` from `sessions.list()` (severance item 2,
// re-sourced from the retired `useAgentSessions`), sorts via the ported
// `sortEpics` (injected-param seam stays pure), and renders the responsive
// 1-3 column grid. No router.
import type { EpicSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import type { SessionInfo } from '../../shared/ipc'
import type { EpicRoadmapSummary } from '../../shared/roadmap/roadmapSummary'
import { CardSkeleton, EmptyState } from '../components/shared'
import { ClipboardList } from 'lucide-react'
import { runningCountByEpic as buildRunningCountByEpic } from './planningSessions'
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

  const runningCounts = buildRunningCountByEpic(sessions)
  const sorted = sortEpics(epics, runningCounts)

  return (
    <div className="cfab-epic-list">
      {sorted.map((epic) => (
        <EpicCard
          key={epic.slug}
          epic={epic}
          runningCount={runningCounts.get(epic.slug) ?? 0}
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
