// NodeContextMenu (RD d11-planning-panels R3, D:8 `ContextMenu`). For an
// epic node: Open epic / Open board filtered / Open planner session here
// (all via `onOpenEntity`/`sessions.spawn`, the RD's own enumerated set).
// For a quest/feature node (not explicitly enumerated by the RD, but a
// right-click must do SOMETHING sensible rather than silently no-op): a
// plain "Open" opening that entity's own document.
import { Eye, LayoutGrid, Terminal as TerminalIcon } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import type { PlanningNodeKind } from './graphSync'
import { ContextMenu, toastCliError, type ContextMenuItem } from '../components/shared'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { openPlanningBoardPanel } from '../workbench/openEntity'

export interface NodeContextMenuState {
  x: number
  y: number
  kind: PlanningNodeKind
  epicSlug: string
  slug: string
}

export interface NodeContextMenuProps {
  state: NodeContextMenuState
  onOpenEntity: (ref: EntityRef) => void
  onClose: () => void
}

export function NodeContextMenu({ state, onOpenEntity, onClose }: NodeContextMenuProps) {
  const openTerminal = useOpenTerminal()

  function handleOpen(): void {
    if (state.kind === 'epic') {
      onOpenEntity({ entityType: 'epic', ref: { epic: state.epicSlug } })
    } else if (state.kind === 'quest') {
      onOpenEntity({ entityType: 'quest', ref: { epic: state.epicSlug, quest: state.slug } })
    } else {
      onOpenEntity({ entityType: 'feature', ref: { epic: state.epicSlug, feature: state.slug } })
    }
  }

  function handleOpenPlannerSession(): void {
    void openTerminal({
      agentType: 'planner',
      attachment: { type: 'epic', ref: state.epicSlug },
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: '' }
    }).catch((err: unknown) => toastCliError({ message: err instanceof Error ? err.message : String(err) }))
  }

  const items: ContextMenuItem[] =
    state.kind === 'epic'
      ? [
          { label: 'Open epic', icon: Eye, action: handleOpen },
          { label: 'Open board filtered', icon: LayoutGrid, action: () => openPlanningBoardPanel(state.epicSlug) },
          { label: 'Open planner session here', icon: TerminalIcon, action: handleOpenPlannerSession }
        ]
      : [{ label: 'Open', icon: Eye, action: handleOpen }]

  return <ContextMenu items={items} x={state.x} y={state.y} onClose={onClose} />
}

export default NodeContextMenu
