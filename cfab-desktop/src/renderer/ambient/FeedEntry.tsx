// FeedEntry (RD d14-ambient-layer R1/R4, component-catalog §9.1) -- one
// classified line: a relative timestamp, a domain icon (Knowledge/Planning/
// Factory/Branch), the classified human sentence (D:4's `classification`,
// rendered as-is -- the feed never re-derives it), an inline `EntityChip`
// (D:8) when the entry resolves to an openable entity, and the expandable
// burst-count affordance for a coalesced entry (`count > 1`).
//
// `role=button` + Enter-activation (R4's "the feed half of keyboard-first",
// shipped with the feed rather than bolted on later) applies ONLY when the
// entry actually resolves to something `onOpenEntity` can open -- an entry
// with no resolvable `entityRef` (or a topic-domain kind this feature has
// no honest chip target for, `entityRefAdapter.ts`) renders as a plain,
// non-interactive row: there is nothing for Enter to open.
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
