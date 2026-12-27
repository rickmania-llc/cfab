// `useEpics` keys its query on `['epics']` alone, so the status filter is applied here and not passed to it.
import { useState } from 'react'
import { ClipboardList } from 'lucide-react'
import { EmptyState, CardSkeleton, type StatusFilterMode } from '../components/shared'
import { useEpics, useRoadmaps } from './hooks/usePlanning'
import { roadmapsByEpic } from '../../shared/roadmap/roadmapSummary'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { useTerminalSessions } from '../hooks/useTerminal'
import { NavigatorHeader } from './NavigatorHeader'
import { PlanningTree } from './PlanningTree'
import { openEntity } from '../workbench/openEntity'
import './planning.css'

export function PlanningNavigator() {
  const [filter, setFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState<StatusFilterMode>('active')
  const { data: epicsResponse, isLoading } = useEpics()
  const { data: roadmapEntries } = useRoadmaps()
  const { capabilities } = useCliCapabilities()
  const { sessions } = useTerminalSessions()

  const epics = epicsResponse?.epics ?? []
  const visibleEpics =
    statusFilter === 'archived' ? epics.filter((epic) => epic.status === 'archived') : epics.filter((epic) => epic.status !== 'archived')

  return (
    <div className="cfab-planning-navigator">
      <NavigatorHeader
        filter={filter}
        onFilterChange={setFilter}
        statusFilter={statusFilter}
        onStatusFilterChange={setStatusFilter}
      />
      <div className="cfab-planning-navigator__body">
        {isLoading && epics.length === 0 ? (
          <CardSkeleton count={3} />
        ) : visibleEpics.length === 0 ? (
          <EmptyState
            icon={ClipboardList}
            message={statusFilter === 'archived' ? 'No archived epics' : 'No epics found'}
            hint="Create one with the /cfab-planner command."
          />
        ) : (
          <PlanningTree
            epics={visibleEpics}
            sessions={sessions}
            capabilities={capabilities}
            roadmapsByEpic={roadmapsByEpic(roadmapEntries ?? [])}
            roadmapsAvailable={roadmapEntries !== undefined}
            filter={filter}
            onOpenEntity={openEntity}
          />
        )}
      </div>
    </div>
  )
}

export default PlanningNavigator
