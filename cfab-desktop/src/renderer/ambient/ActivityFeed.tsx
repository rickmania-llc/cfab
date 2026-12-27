// Only renders `feedStore`. The subscriptions are in `useActivityIngest` at the app root: collapsing the panel
// unmounts this component, and the channel has no replay.
import type { FC } from 'react'
import { Radio } from 'lucide-react'
import { EmptyState } from '../components/shared'
import type { EntityRef } from '../../shared/entity'
import { openEntity } from '../workbench/openEntity'
import { useNowTick } from '../terminal/uptime'
import { useFeedStore } from './feedStore'
import { FeedHeader } from './FeedHeader'
import { FeedEntry } from './FeedEntry'
import { BranchDivider } from './BranchDivider'
import './ambient.css'

export const ActivityFeed: FC = () => {
  const items = useFeedStore((state) => state.items)
  const pending = useFeedStore((state) => state.pending)
  const paused = useFeedStore((state) => state.paused)
  const activeFilters = useFeedStore((state) => state.activeFilters)
  const followMode = useFeedStore((state) => state.followMode)
  const expandedIds = useFeedStore((state) => state.expandedIds)
  const now = useNowTick()

  function handleOpenEntity(ref: EntityRef): void {
    openEntity(ref)
  }

  const visibleItems = items.filter(
    (item) => item.kind === 'divider' || item.domain === null || activeFilters.has(item.domain)
  )

  return (
    <div className="cfab-activity-feed">
      <FeedHeader
        activeFilters={activeFilters}
        onToggleFilter={(domain) => useFeedStore.getState().toggleFilter(domain)}
        followMode={followMode}
        onToggleFollowMode={() => useFeedStore.getState().setFollowMode(!followMode)}
        paused={paused}
        onTogglePaused={() => useFeedStore.getState().setPaused(!paused)}
        pendingCount={pending.length}
      />
      <div className="cfab-activity-feed__body">
        {visibleItems.length === 0 ? (
          <EmptyState icon={Radio} message="Watching ~/.cfab — activity will appear here" />
        ) : (
          visibleItems.map((item) =>
            item.kind === 'divider' ? (
              <BranchDivider key={item.id} timestamp={item.timestamp} />
            ) : (
              <FeedEntry
                key={item.id}
                item={item}
                now={now}
                expanded={expandedIds.has(item.id)}
                onToggleExpand={(id) => useFeedStore.getState().toggleExpanded(id)}
                onOpenEntity={handleOpenEntity}
              />
            )
          )
        )}
      </div>
    </div>
  )
}

export default ActivityFeed
