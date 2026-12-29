import { AlertTriangle, Flag, Play, Route, SquareArrowOutUpRight } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import type { RoadmapListEntry, RoadmapSummary } from '../../../shared/types/roadmap'
import { ROADMAP_STATUSES, roadmapStatusStyle } from '../../../shared/roadmap/roadmapStatus'
import { BotFaces } from '../../bots/BotFaces'
import { useBotsOn } from '../planningSessions'
import { RelativeDate } from './RelativeDate'
import './roadmap.css'

export interface RoadmapCardProps {
  entry: RoadmapListEntry
  onOpenEntity: (ref: EntityRef) => void
  onContinue: (slug: string) => void
}

function StatusBar({ entry }: { entry: RoadmapSummary }) {
  const segments = ROADMAP_STATUSES.map((status) => ({ status, count: entry.counts.by_status[status], style: roadmapStatusStyle(status) }))
  const label = segments.map((segment) => `${segment.count} ${segment.style.label.toLowerCase()}`).join(', ')
  return (
    <div className="cfab-roadmap-bar" role="img" aria-label={label}>
      {segments
        .filter((segment) => segment.count > 0)
        .map((segment) => (
          <span
            key={segment.status}
            className="cfab-roadmap-bar__segment"
            title={`${segment.count} ${segment.style.label.toLowerCase()}`}
            style={{ flexGrow: segment.count, background: `var(--cfab-${segment.style.token}-bg)`, borderColor: `var(--cfab-${segment.style.token})` }}
          />
        ))}
    </div>
  )
}

export function RoadmapCard({ entry, onOpenEntity, onContinue }: RoadmapCardProps) {
  const bots = useBotsOn({ kind: 'roadmap', epic: entry.epic, roadmap: entry.slug })
  const open = (): void => onOpenEntity({ entityType: 'roadmap', ref: { epic: entry.epic, roadmap: entry.slug } })
  const actions = (
    <div className="cfab-roadmap-card__actions">
      <button type="button" className="cfab-roadmap-card__button" onClick={open}>
        <SquareArrowOutUpRight size={12} aria-hidden="true" /> Open
      </button>
      <button type="button" className="cfab-roadmap-card__button" onClick={() => onContinue(entry.slug)}>
        <Play size={12} aria-hidden="true" /> Continue
      </button>
    </div>
  )

  if (!entry.valid) {
    const n = entry.problems.length
    return (
      <div className="cfab-roadmap-card cfab-roadmap-card--invalid">
        <div className="cfab-roadmap-card__title">
          <AlertTriangle size={14} className="cfab-roadmap-warning" aria-hidden="true" />
          <span>{entry.slug}</span>
          <BotFaces bots={bots} work={{ kind: 'roadmap', epic: entry.epic, roadmap: entry.slug }} />
        </div>
        <div className="cfab-roadmap-muted">Can&apos;t read this roadmap: {n} problem{n === 1 ? '' : 's'}</div>
        {actions}
      </div>
    )
  }

  return (
    <div className="cfab-roadmap-card">
      <div className="cfab-roadmap-card__title" title={entry.summary ?? undefined}>
        <Route size={14} aria-hidden="true" />
        <span className="cfab-roadmap-ellipsis">{entry.name}</span>
        <BotFaces bots={bots} work={{ kind: 'roadmap', epic: entry.epic, roadmap: entry.slug }} />
      </div>
      <StatusBar entry={entry} />
      <div className="cfab-roadmap-card__meta">
        {entry.counts.open_asks > 0 && (
          <span className="cfab-roadmap-card__asks">
            <Flag size={12} aria-hidden="true" /> {entry.counts.open_asks} waiting on you
          </span>
        )}
        <span className="cfab-roadmap-muted">
          Updated <RelativeDate at={entry.last_activity_at} />
        </span>
      </div>
      {entry.latest_log?.summary && (
        <div className="cfab-roadmap-ellipsis cfab-roadmap-card__log" title={entry.latest_log.summary}>
          {entry.latest_log.summary}
        </div>
      )}
      {actions}
    </div>
  )
}

export default RoadmapCard
