import type { KeyboardEvent, MouseEvent } from 'react'
import { Flag, Route } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import type { EpicRoadmapSummary } from '../../../shared/roadmap/roadmapSummary'
import './roadmap.css'

export interface RoadmapBadgeProps {
  epicSlug: string
  summary: EpicRoadmapSummary
  onOpenEntity: (ref: EntityRef) => void
}

export function RoadmapBadge({ epicSlug, summary, onOpenEntity }: RoadmapBadgeProps) {
  function handleClick(event: MouseEvent): void {
    event.stopPropagation()
    onOpenEntity(
      summary.singleSlug
        ? { entityType: 'roadmap', ref: { epic: epicSlug, roadmap: summary.singleSlug } }
        : { entityType: 'epic', ref: { epic: epicSlug } }
    )
  }

  // The card opens on Enter, so the badge's own keys must not reach it.
  function handleKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter' || event.key === ' ') event.stopPropagation()
  }

  const label = summary.active === 1 ? 'Roadmap' : `Roadmaps ${summary.active}`
  return (
    <button
      type="button"
      className="cfab-roadmap-badge"
      title={summary.singleSlug ? `Open roadmap ${summary.singleSlug}` : 'Open the epic'}
      onClick={handleClick}
      onKeyDown={handleKeyDown}
    >
      <Route size={11} aria-hidden="true" />
      <span>{label}</span>
      {summary.openAsks > 0 && (
        <span className="cfab-roadmap-badge__asks">
          · <Flag size={10} aria-hidden="true" /> {summary.openAsks}
        </span>
      )}
      {summary.invalid && <span className="cfab-roadmap-badge__warning" title="A roadmap can't be read" />}
    </button>
  )
}

export default RoadmapBadge
