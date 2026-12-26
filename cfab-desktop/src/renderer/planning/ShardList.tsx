// ShardList (RD d11-planning-panels R5 -- PORT, component-catalog §5.7;
// web-parity containment rework). Mirrors the web `ShardList`: whole-row
// toggle buttons (click selects, click-again deselects), a status icon per
// shard (Circle / spinning Loader2 / CheckCircle), the question at two-line
// clamp with a priority/depends-on meta row, and the "(x/y complete)" list
// header. Sorts by `priority` (port behavior, preserved). Selection stays
// LIFTED to the `quest-detail` panel host (serialized into Dockview params,
// OQ9 Decision 1) -- but this component no longer opens anything itself:
// the selected shard renders in quest-detail's own split pane, never a
// separate Dockview tab.
import { CheckCircle, Circle, FileSearch, Loader2 } from 'lucide-react'
import type { ShardSummary } from '../../shared/types/planning'
import { EmptyState } from '../components/shared'
import { cx } from '../components/shared/classNames'
import './planning.css'
import './questDetail.css'

export interface ShardListProps {
  shards: readonly ShardSummary[]
  selectedShard: string | null
  onSelectShard: (shard: string | null) => void
}

const STATUS_ICONS: Record<ShardSummary['status'], typeof Circle> = {
  pending: Circle,
  in_progress: Loader2,
  complete: CheckCircle
}

const STATUS_COLORS: Record<ShardSummary['status'], string> = {
  pending: 'var(--cfab-status-neutral)',
  in_progress: 'var(--cfab-status-active)',
  complete: 'var(--cfab-status-success)'
}

export function ShardList({ shards, selectedShard, onSelectShard }: ShardListProps) {
  if (shards.length === 0) {
    return <EmptyState icon={FileSearch} message="No shards defined" hint="Stage a research run from the toolbar above." />
  }

  const sorted = [...shards].sort((a, b) => a.priority - b.priority)
  const completeCount = shards.filter((shard) => shard.status === 'complete').length

  return (
    <div className="cfab-select-list">
      <h3 className="cfab-select-list__header">
        Shards ({completeCount}/{shards.length} complete)
      </h3>
      {sorted.map((shard) => {
        const Icon = STATUS_ICONS[shard.status]
        const isSelected = selectedShard === shard.slug
        return (
          <button
            key={shard.slug}
            type="button"
            className={cx('cfab-select-list__row', isSelected && 'cfab-select-list__row--selected')}
            onClick={() => onSelectShard(isSelected ? null : shard.slug)}
          >
            <Icon
              size={14}
              className={cx(
                'cfab-select-list__status-icon',
                shard.status === 'in_progress' && 'cfab-select-list__status-icon--spin'
              )}
              style={{ color: STATUS_COLORS[shard.status] }}
              aria-hidden="true"
            />
            <span className="cfab-select-list__main">
              <span className="cfab-select-list__title cfab-select-list__title--clamp">{shard.question}</span>
              <span className="cfab-select-list__meta">
                <span>Priority: {shard.priority}</span>
                {shard.depends_on.length > 0 && <span>Depends on: {shard.depends_on.join(', ')}</span>}
              </span>
            </span>
          </button>
        )
      })}
    </div>
  )
}

export default ShardList
