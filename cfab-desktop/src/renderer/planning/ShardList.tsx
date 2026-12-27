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
