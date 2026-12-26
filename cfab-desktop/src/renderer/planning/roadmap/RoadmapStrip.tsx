import { useState } from 'react'
import { Archive, Plus, RefreshCw } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import type { SessionInfo } from '../../../shared/ipc'
import type { RoadmapListEntry } from '../../../shared/types/roadmap'
import { stripEntries } from '../../../shared/roadmap/roadmapSummary'
import type { RoadmapQueryResult } from '../hooks/usePlanning'
import { RoadmapCard } from './RoadmapCard'
import { useRoadmapLaunch } from './useRoadmapLaunch'
import './roadmap.css'

export interface RoadmapStripProps {
  epicSlug: string
  roadmaps: RoadmapQueryResult<RoadmapListEntry[]>
  sessions: readonly SessionInfo[]
  onOpenEntity: (ref: EntityRef) => void
}

export function RoadmapStrip({ epicSlug, roadmaps, sessions, onOpenEntity }: RoadmapStripProps) {
  const [showArchived, setShowArchived] = useState(false)
  const launch = useRoadmapLaunch()
  const { data, read, refetch } = roadmaps

  if (!data) {
    if (read?.state !== 'error') return null
    return (
      <div className="cfab-roadmap-strip cfab-roadmap-strip--error">
        <span className="cfab-roadmap-muted">{read.message}</span>
        <button type="button" className="cfab-roadmap-card__button" onClick={refetch}>
          <RefreshCw size={12} aria-hidden="true" /> Retry
        </button>
      </div>
    )
  }

  const { cards, archived } = stripEntries(data, epicSlug)
  const start = (): void => launch({ kind: 'start', epic: epicSlug })
  const onContinue = (slug: string): void => launch({ kind: 'continue', epic: epicSlug, slug })
  const shown = showArchived ? [...cards, ...archived] : cards

  return (
    <div className="cfab-roadmap-strip">
      {shown.map((entry) => (
        <RoadmapCard key={entry.slug} entry={entry} sessions={sessions} onOpenEntity={onOpenEntity} onContinue={onContinue} />
      ))}
      {cards.length === 0 && (
        <button type="button" className="cfab-roadmap-strip__start" onClick={start}>
          <Plus size={13} aria-hidden="true" /> Start a roadmap
        </button>
      )}
      {archived.length > 0 && (
        <button
          type="button"
          className="cfab-roadmap-strip__archived"
          aria-expanded={showArchived}
          onClick={() => setShowArchived((value) => !value)}
        >
          <Archive size={12} aria-hidden="true" /> {archived.length} archived
        </button>
      )}
      {cards.length > 0 && (
        <button type="button" className="cfab-roadmap-strip__new" onClick={start}>
          <Plus size={12} aria-hidden="true" /> New roadmap
        </button>
      )}
    </div>
  )
}

export default RoadmapStrip
