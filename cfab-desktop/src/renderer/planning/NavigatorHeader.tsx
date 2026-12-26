// NavigatorHeader (RD d11-planning-panels R1) -- "Planning" title +
// SearchField (D:8 -- local tree filter, distinct from the global palette)
// + StatusFilter (D:8 -- the two-mode active|archived toggle) + toolbar
// (open Board -> R2; open Graph -> R3; New Epic -> R-F1,
// d16-desktop-punch-list).
import { LayoutGrid, Plus, Waypoints } from 'lucide-react'
import { SearchField, StatusFilter, toastCliError, type StatusFilterMode } from '../components/shared'
import { openPlanningBoardPanel, openPlanningGraphPanel } from '../workbench/openEntity'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import './planning.css'

export interface NavigatorHeaderProps {
  filter: string
  onFilterChange: (value: string) => void
  statusFilter: StatusFilterMode
  onStatusFilterChange: (mode: StatusFilterMode) => void
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export function NavigatorHeader({ filter, onFilterChange, statusFilter, onStatusFilterChange }: NavigatorHeaderProps) {
  const openTerminal = useOpenTerminal()

  // R-F1: stages a `/cfab-planner` "create epic" session -- mirrors
  // `EpicDetail.tsx`'s own `handleNewQuest`/`handleNewFeature` pattern
  // (the RD's named pattern to copy), minus an `attachment` (a NEW epic
  // has nothing to attach to yet).
  function handleNewEpic(): void {
    void openTerminal({
      agentType: 'planner',
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ' create epic' }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  return (
    <div className="cfab-navigator-header">
      <div className="cfab-navigator-header__row">
        <span className="cfab-navigator-header__title">Planning</span>
        <div className="cfab-navigator-header__toolbar">
          <button type="button" title="New Epic" aria-label="New Epic" onClick={handleNewEpic}>
            <Plus size={14} />
          </button>
          <button type="button" title="Open Board" aria-label="Open Board" onClick={() => openPlanningBoardPanel()}>
            <LayoutGrid size={14} />
          </button>
          <button type="button" title="Open Graph" aria-label="Open Graph" onClick={openPlanningGraphPanel}>
            <Waypoints size={14} />
          </button>
        </div>
      </div>
      <SearchField value={filter} onChange={onFilterChange} placeholder="Filter epics…" ariaLabel="Filter epics" />
      <StatusFilter value={statusFilter} onChange={onStatusFilterChange} />
    </div>
  )
}

export default NavigatorHeader
