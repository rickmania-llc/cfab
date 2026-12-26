// The survey-everything view: the header carries the filtered epic count, the status filter, a Cards/Graph
// toggle persisted like the web's, and the New Epic and Import... actions; `epicFilter` narrows the card list
// to one epic (the graph view fetches its own, unfiltered).
import { useState } from 'react'
import { Download, Mountain, Plus } from 'lucide-react'
import type { DockviewPanelApi } from 'dockview-react'
import { ViewToggle, StatusFilter, toastCliError, type StatusFilterMode } from '../components/shared'
import type { EntityRef } from '../../shared/entity'
import type { EpicSummary } from '../../shared/types/planning'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { useEpics, useRoadmaps } from './hooks/usePlanning'
import { summarizeRoadmapsByEpic } from '../../shared/roadmap/roadmapSummary'
import { useTerminalSessions } from '../hooks/useTerminal'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { EpicList } from './EpicList'
import { PlanningGraph } from './PlanningGraph'
import { EpicExportDialog } from './epicBundle/EpicExportDialog'
import { EpicImportDialog } from './epicBundle/EpicImportDialog'
import { ZIP_FILTERS } from '../knowledge/bundle/bundleModel'
import { cx } from '../components/shared/classNames'
import './planningBoard.css'

export interface PlanningBoardProps {
  epicFilter?: string
  panelApi?: DockviewPanelApi
  onOpenEntity: (ref: EntityRef) => void
}

type BoardView = 'cards' | 'graph'

const VIEW_STORAGE_KEY = 'cfab-desktop-planning-view'

function loadStoredView(): BoardView {
  try {
    return window.localStorage.getItem(VIEW_STORAGE_KEY) === 'graph' ? 'graph' : 'cards'
  } catch {
    return 'cards'
  }
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export function PlanningBoard({ epicFilter, panelApi, onOpenEntity }: PlanningBoardProps) {
  const [statusFilter, setStatusFilter] = useState<StatusFilterMode>('active')
  const [view, setView] = useState<BoardView>(loadStoredView)
  const { data: epicsResponse, isLoading } = useEpics()
  const { data: roadmapEntries } = useRoadmaps()
  const { sessions } = useTerminalSessions()
  const openTerminal = useOpenTerminal()
  const { capabilities } = useCliCapabilities()
  const canExport = capabilities?.export?.available ?? false
  const canImport = capabilities?.['import preview']?.available ?? false
  const [exportEpic, setExportEpic] = useState<EpicSummary | null>(null)
  const [importFile, setImportFile] = useState<string | null>(null)

  const allEpics = epicsResponse?.epics ?? []
  const byStatus =
    statusFilter === 'archived' ? allEpics.filter((epic) => epic.status === 'archived') : allEpics.filter((epic) => epic.status !== 'archived')
  const visibleEpics = epicFilter ? byStatus.filter((epic) => epic.slug === epicFilter) : byStatus

  function handleViewChange(value: string): void {
    const next: BoardView = value === 'graph' ? 'graph' : 'cards'
    setView(next)
    try {
      window.localStorage.setItem(VIEW_STORAGE_KEY, next)
    } catch {
      /* persistence is best-effort */
    }
  }

  // R-F1: stages a `/cfab-planner` "create epic" session -- same
  // staged-command pattern `EpicDetail.tsx`'s New Quest/New Feature
  // buttons use, minus an `attachment` (a NEW epic has nothing to attach
  // to yet). Board header's own copy of the same affordance
  // `NavigatorHeader.tsx` carries in the navigator toolbar.
  function handleNewEpic(): void {
    void openTerminal({
      agentType: 'planner',
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ' create epic' }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  async function handleImport(): Promise<void> {
    const file = await window.cfab.cli.pickOpenFile({ title: 'Import epic bundle', filters: ZIP_FILTERS })
    if (file) setImportFile(file)
  }

  return (
    <div className="cfab-planning-board">
      <div className="cfab-planning-board__header">
        <h2 className="cfab-planning-board__title">
          <Mountain size={16} aria-hidden="true" /> Epics ({visibleEpics.length})
        </h2>
        <StatusFilter value={statusFilter} onChange={setStatusFilter} />
        <ViewToggle value={view} onChange={handleViewChange} />
        <button type="button" onClick={handleNewEpic} className="cfab-planning-board__new-epic">
          <Plus size={13} /> New Epic
        </button>
        <button
          type="button"
          onClick={() => void handleImport()}
          className="cfab-planning-board__new-epic"
          disabled={!canImport}
          title={canImport ? 'Import an epic bundle' : 'Import needs a newer cfab'}
        >
          <Download size={13} /> Import…
        </button>
      </div>
      <div className={cx('cfab-planning-board__body', view === 'graph' && 'cfab-planning-board__body--graph')}>
        {view === 'cards' ? (
          <EpicList
            epics={visibleEpics}
            sessions={sessions}
            roadmapSummaries={summarizeRoadmapsByEpic(roadmapEntries ?? [])}
            isLoading={isLoading}
            onOpenEntity={onOpenEntity}
            onExport={setExportEpic}
            canExport={canExport}
          />
        ) : (
          <PlanningGraph onOpenEntity={onOpenEntity} panelApi={panelApi} />
        )}
      </div>
      {exportEpic && <EpicExportDialog epic={exportEpic} onClose={() => setExportEpic(null)} />}
      {importFile && <EpicImportDialog file={importFile} onClose={() => setImportFile(null)} />}
    </div>
  )
}

export default PlanningBoard
