// One line of the activity feed. It is a button only when its entity can be opened.
import type { KeyboardEvent } from 'react'
import { Compass, Factory as FactoryIcon, GitBranch, Layers } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { EntityChip } from '../components/shared'
import type { EntityRef } from '../../shared/entity'
import { toChipEntityRef } from './entityRefAdapter'
import type { FeedDomain, FeedEntryItem } from './feedStore'

const DOMAIN_ICONS: Record<FeedDomain, LucideIcon> = {
  knowledge: Layers,
  planning: Compass,
  factory: FactoryIcon,
  branch: GitBranch
}

function formatRelativeTime(timestamp: number, now: number): string {
  const deltaSec = Math.max(0, Math.floor((now - timestamp) / 1000))
  if (deltaSec < 60) return `${deltaSec}s`
  const deltaMin = Math.floor(deltaSec / 60)
  if (deltaMin < 60) return `${deltaMin}m`
  const deltaHour = Math.floor(deltaMin / 60)
  if (deltaHour < 24) return `${deltaHour}h`
  return `${Math.floor(deltaHour / 24)}d`
}

export interface FeedEntryProps {
  item: FeedEntryItem
  now: number
  expanded: boolean
  onToggleExpand: (id: string) => void
  onOpenEntity: (ref: EntityRef) => void
}

export function FeedEntry({ item, now, expanded, onToggleExpand, onOpenEntity }: FeedEntryProps) {
  const { entry, domain } = item
  const Icon = domain ? DOMAIN_ICONS[domain] : Layers
  const chipRef = entry.entityRef ? toChipEntityRef(entry.entityRef) : null
  const isBurst = entry.count > 1

  function handleOpen(): void {
    if (chipRef) onOpenEntity(chipRef)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      handleOpen()
    }
  }

  return (
    <div
      className="cfab-feed-entry"
      role={chipRef ? 'button' : undefined}
      tabIndex={chipRef ? 0 : undefined}
      onClick={chipRef ? handleOpen : undefined}
      onKeyDown={chipRef ? handleKeyDown : undefined}
    >
      <Icon size={13} className="cfab-feed-entry__icon" aria-hidden="true" />
      <div className="cfab-feed-entry__body">
        <div className="cfab-feed-entry__line">
          <span className="cfab-feed-entry__text">{entry.classification}</span>
          {chipRef && <EntityChip target={chipRef} onOpenEntity={onOpenEntity} />}
          {isBurst && (
            <button
              type="button"
              className="cfab-feed-entry__burst"
              aria-expanded={expanded}
              onClick={(event) => {
                event.stopPropagation()
                onToggleExpand(item.id)
              }}
            >
              +{entry.count}
            </button>
          )}
        </div>
        {isBurst && expanded && (
          <p className="cfab-feed-entry__detail">
            {entry.count} updates coalesced into this entry (D:4 reports the count only -- the
            individual writes aren't retained).
          </p>
        )}
      </div>
      <span className="cfab-feed-entry__time" title={new Date(entry.timestamp).toLocaleString()}>
        {formatRelativeTime(entry.timestamp, now)}
      </span>
    </div>
  )
}

export default FeedEntry
