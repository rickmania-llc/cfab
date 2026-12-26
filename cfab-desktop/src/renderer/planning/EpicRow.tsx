// EpicRow (RD d11-planning-panels R1, component-catalog §5.1 -- Level 1 of
// the PlanningTree). Mountain icon + epic name + mini StatusBadge + a
// pulsing RunningAgentIndicator (sourced from `sessions.list()` attachment-
// filtered on the epic-slug equivalent -- severance item 2, never the
// retired agent store). Opens `epic-detail` via `onOpenEntity` (R8);
// expands into QuestRow/FeatureRow children (fetched via `useEpic`, lazily
// rendered only while expanded, mirroring `knowledge/ProjectRow.tsx`'s own
// precedent). The context menu offers Open / Open Board filtered / Open
// planner session here (staged, visible-not-executed) / Archive-Unarchive
// (ConfirmDialog + `cli.mutate`, Unarchive disabled-with-tooltip while
// D:1-pending) / Delete (disabled while agents are attached, else
// ConfirmDialog).
import { useState, type MouseEvent as ReactMouseEvent } from 'react'
import {
  Archive,
  ArchiveRestore,
  ChevronDown,
  ChevronRight,
  LayoutGrid,
  Mountain,
  Terminal as TerminalIcon,
  Trash2
} from 'lucide-react'
import type { EpicSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import type { SessionInfo } from '../../shared/ipc'
import type { VerbCapabilityMap } from '../../shared/types/cli'
import type { RoadmapListEntry } from '../../shared/types/roadmap'
import { roadmapDeleteNote } from '../../shared/roadmap/roadmapSummary'
import {
  ConfirmDialog,
  ContextMenu,
  StatusBadge,
  toastCliError,
  toastCliSuccess,
  type ContextMenuItem
} from '../components/shared'
import { useEpic, useUpdateEpicStatus, useDeleteEpic } from './hooks/usePlanning'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { openPlanningBoardPanel } from '../workbench/openEntity'
import { runningCountForEpic, sessionsForEpic } from './planningSessions'
import { RunningAgentIndicator } from './RunningAgentIndicator'
import { QuestRow } from './QuestRow'
import { FeatureRow } from './FeatureRow'
import { RoadmapRow } from './roadmap/RoadmapRow'
import './planning.css'

export interface EpicRowProps {
  epic: EpicSummary
  sessions: readonly SessionInfo[]
  capabilities: VerbCapabilityMap | null
  roadmaps: readonly RoadmapListEntry[]
  roadmapsAvailable: boolean
  onOpenEntity: (ref: EntityRef) => void
}

interface MenuState {
  x: number
  y: number
}

type ConfirmAction = 'archive' | 'unarchive' | 'delete'

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export function EpicRow({ epic, sessions, capabilities, roadmaps, roadmapsAvailable, onOpenEntity }: EpicRowProps) {
  const [expanded, setExpanded] = useState(false)
  const [menu, setMenu] = useState<MenuState | null>(null)
  const [confirmAction, setConfirmAction] = useState<ConfirmAction | null>(null)

  const { data: detail } = useEpic(epic.slug)
  const { updateEpicStatus, isPending: statusPending } = useUpdateEpicStatus()
  const { deleteEpic, isPending: deletePending } = useDeleteEpic()
  const openTerminal = useOpenTerminal()

  const runningCount = runningCountForEpic(sessions, epic.slug)
  const hasAttachedSessions = sessionsForEpic(sessions, epic.slug).length > 0
  const unarchiveAvailable = capabilities?.['unarchive-epic']?.available ?? false

  function handleOpen(): void {
    onOpenEntity({ entityType: 'epic', ref: { epic: epic.slug } })
  }

  function handleOpenBoardFiltered(): void {
    openPlanningBoardPanel(epic.slug)
  }

  function handleOpenPlannerSession(): void {
    void openTerminal({
      agentType: 'planner',
      attachment: { type: 'epic', ref: epic.slug },
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: '' }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleContextMenu(event: ReactMouseEvent): void {
    event.preventDefault()
    setMenu({ x: event.clientX, y: event.clientY })
  }

  async function handleConfirm(): Promise<void> {
    const action = confirmAction
    if (!action) return
    try {
      if (action === 'archive') {
        await updateEpicStatus(epic.slug, 'archived')
        toastCliSuccess(`Epic archived — ${epic.slug}`)
      } else if (action === 'unarchive') {
        await updateEpicStatus(epic.slug, 'active')
        toastCliSuccess(`Epic unarchived — ${epic.slug}`)
      } else {
        await deleteEpic(epic.slug)
        toastCliSuccess(`Epic deleted — ${epic.slug}`)
      }
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    } finally {
      setConfirmAction(null)
    }
  }

  const menuItems: ContextMenuItem[] = [
    { label: 'Open', action: handleOpen },
    { label: 'Open Board filtered', icon: LayoutGrid, action: handleOpenBoardFiltered },
    { label: 'Open planner session here', icon: TerminalIcon, action: handleOpenPlannerSession },
    epic.status === 'archived'
      ? {
          label: 'Unarchive',
          icon: ArchiveRestore,
          disabled: !unarchiveAvailable,
          tooltip: unarchiveAvailable ? undefined : 'Unarchive — CLI verb not yet available',
          action: () => setConfirmAction('unarchive')
        }
      : { label: 'Archive', icon: Archive, action: () => setConfirmAction('archive') },
    {
      label: 'Delete',
      icon: Trash2,
      destructive: true,
      disabled: hasAttachedSessions,
      tooltip: hasAttachedSessions ? 'Stop the attached agent sessions first' : undefined,
      action: () => setConfirmAction('delete')
    }
  ]

  const quests = detail?.quests ?? []
  const features = detail?.features ?? []

  const dialogCopy: Record<ConfirmAction, { title: string; message: string; confirmLabel: string }> = {
    archive: {
      title: `Archive ${epic.name}?`,
      message: 'The epic moves to the archived filter until unarchived.',
      confirmLabel: 'Archive'
    },
    unarchive: {
      title: `Unarchive ${epic.name}?`,
      message: 'The epic returns to the active filter.',
      confirmLabel: 'Unarchive'
    },
    delete: {
      title: `Delete ${epic.name}?`,
      message: ['This cannot be undone. The store refuses if the epic still has quests or features.', roadmapDeleteNote(roadmaps.length)]
        .filter(Boolean)
        .join(' '),
      confirmLabel: 'Delete'
    }
  }

  return (
    <div className="cfab-planning-row cfab-planning-row--epic">
      {/* Web-parity click model (consistent with QuestRow/FeatureRow):
          single click on the row OPENS the epic (and expands it); only the
          chevron toggles expansion without opening. */}
      <button
        type="button"
        className="cfab-planning-row__header"
        onClick={() => {
          setExpanded(true)
          handleOpen()
        }}
        onContextMenu={handleContextMenu}
        aria-expanded={expanded}
      >
        <span
          className="cfab-planning-row__chevron-hit"
          title={expanded ? 'Collapse' : 'Expand'}
          onClick={(event) => {
            event.stopPropagation()
            setExpanded((value) => !value)
          }}
        >
          {expanded ? (
            <ChevronDown size={13} className="cfab-planning-row__chevron" />
          ) : (
            <ChevronRight size={13} className="cfab-planning-row__chevron" />
          )}
        </span>
        <Mountain size={13} className="cfab-planning-row__icon" aria-hidden="true" />
        <span className="cfab-planning-row__name">{epic.name}</span>
        <StatusBadge status={epic.status} type="epic" showIcon={false} className="cfab-planning-row__badge--mini" />
        <RunningAgentIndicator count={runningCount} />
      </button>

      {expanded && (
        <div className="cfab-planning-row__children">
          {roadmaps.length === 0 && quests.length === 0 && features.length === 0 ? (
            <div className="cfab-planning-row__empty-children">
              {roadmapsAvailable ? 'No roadmaps, quests or features yet' : 'No quests or features yet'}
            </div>
          ) : (
            <>
              {roadmaps.map((entry) => (
                <RoadmapRow key={entry.slug} entry={entry} onOpenEntity={onOpenEntity} />
              ))}
              {quests.map((quest) => (
                <QuestRow key={quest.slug} epicSlug={epic.slug} quest={quest} onOpenEntity={onOpenEntity} />
              ))}
              {features.map((feature) => (
                <FeatureRow
                  key={feature.slug}
                  epicSlug={epic.slug}
                  feature={feature}
                  capabilities={capabilities}
                  onOpenEntity={onOpenEntity}
                />
              ))}
            </>
          )}
        </div>
      )}

      {menu && <ContextMenu items={menuItems} x={menu.x} y={menu.y} onClose={() => setMenu(null)} />}

      <ConfirmDialog
        isOpen={confirmAction !== null}
        isPending={statusPending || deletePending}
        title={confirmAction ? dialogCopy[confirmAction].title : ''}
        message={confirmAction ? dialogCopy[confirmAction].message : ''}
        confirmLabel={confirmAction ? dialogCopy[confirmAction].confirmLabel : 'Confirm'}
        variant="destructive"
        onConfirm={() => void handleConfirm()}
        onClose={() => setConfirmAction(null)}
      />
    </div>
  )
}

export default EpicRow
