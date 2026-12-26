// PlanningNavigator (RD d11-planning-panels R1, panel-catalog §4.2,
// component-catalog §5.1; NEW compact form of the `PlanningPage` data). The
// left-dock `planning-navigator` panel, opened by activity rail **P** (D:7).
// Live, watcher-driven (`useEpics`, R7 -- never a poll). Registered directly
// at the `planning-navigator` panel-registry name (R1/R8) -- no separate
// panel-host wrapper, mirroring D:9's `agents-navigator` / D:10's
// `knowledge-navigator` precedent: a global navigator carries no
// per-instance `params` identity to lift a host wrapper around.
//
// The StatusFilter (two-mode `active|archived`) is a CLIENT-SIDE filter
// over the frozen `useEpics()`'s full result, same as the SearchField's
// name filter (`PlanningTree`) -- the frozen hook's `queryKey` stays the
// bare `['epics']` (R7's "signatures/queryKeys/return types verbatim"), so
// the filter mode is never baked into the query identity; `'active'` shows
// every non-archived epic (`active`/`complete`), `'archived'` shows only
// `archived` ones.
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
