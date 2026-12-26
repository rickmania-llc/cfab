// QuestRow (RD d11-planning-panels R1, component-catalog §5.1 -- Level 2 of
// the PlanningTree). Compass icon + quest name + status dot. Opens
// `quest-detail` via the standardized `onOpenEntity(ref)` (R8) -- no context
// menu (the RD's own Context Menus bullet enumerates Epic and Feature rows
// only).
import { Compass } from 'lucide-react'
import type { QuestSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import { statusConfig } from '../components/shared/StatusBadge'
import './planning.css'

export interface QuestRowProps {
  epicSlug: string
  quest: QuestSummary
  onOpenEntity: (ref: EntityRef) => void
}

export function QuestRow({ epicSlug, quest, onOpenEntity }: QuestRowProps) {
  const dotColor = statusConfig[quest.status]?.color ?? 'var(--cfab-status-neutral)'

  function handleOpen(): void {
    onOpenEntity({ entityType: 'quest', ref: { epic: epicSlug, quest: quest.slug } })
  }

  return (
    <button type="button" className="cfab-planning-row__leaf" onClick={handleOpen}>
      <Compass size={12} className="cfab-planning-row__icon" aria-hidden="true" />
      <span className="cfab-planning-row__dot" style={{ background: dotColor }} aria-hidden="true" />
      <span className="cfab-planning-row__name">{quest.name}</span>
    </button>
  )
}

export default QuestRow
