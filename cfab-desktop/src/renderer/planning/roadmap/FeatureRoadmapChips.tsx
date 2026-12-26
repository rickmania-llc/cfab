import { Route } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import type { FeatureRoadmapItem, RoadmapListEntry } from '../../../shared/types/roadmap'
import { chipLabel } from '../../../shared/roadmap/roadmapStatus'
import { cx } from '../../components/shared/classNames'
import './roadmap.css'

export interface FeatureRoadmapChipsProps {
  epicSlug: string
  items: readonly FeatureRoadmapItem[]
  roadmaps: readonly RoadmapListEntry[]
  onOpenEntity: (ref: EntityRef) => void
}

export function FeatureRoadmapChips({ epicSlug, items, roadmaps, onOpenEntity }: FeatureRoadmapChipsProps) {
  const archived = new Set(
    roadmaps.filter((entry) => entry.epic === epicSlug && entry.valid && entry.status === 'archived').map((entry) => entry.slug)
  )
  return (
    <>
      {items.map((entry) => {
        const isArchived = archived.has(entry.roadmap)
        return (
          <button
            key={`${entry.roadmap}:${entry.item}`}
            type="button"
            className={cx('cfab-roadmap-chip', isArchived && 'cfab-roadmap-chip--archived')}
            title={isArchived ? 'Archived roadmap' : entry.title}
            onClick={() => onOpenEntity({ entityType: 'roadmap', ref: { epic: epicSlug, roadmap: entry.roadmap, item: entry.item } })}
          >
            <Route size={11} aria-hidden="true" />
            {chipLabel(entry)}
          </button>
        )
      })}
    </>
  )
}

export default FeatureRoadmapChips
