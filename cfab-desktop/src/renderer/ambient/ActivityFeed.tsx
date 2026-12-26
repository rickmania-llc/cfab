// ActivityFeed (RD d14-ambient-layer R1, component-catalog §9.1;
// panel-catalog §4.6) -- the right-dock panel registered under D:7's
// reserved `activity-feed` name (`panelRegistry.ts`), replacing its
// placeholder stub. RENDERS the FULL classified `activity:entry` stream
// (D:4 R7) plus the global `store:reloaded` boundary out of `feedStore` --
// never a single `topic:<name>`, never raw fs events, **never a poll**.
//
// The subscriptions themselves moved OUT of this component to
// `useActivityIngest()` at the app root (D:17 triage, QC W-1): D:17 R4's
// plain-chrome host unmounts this component on collapse, and a component
// that owns the app's only subscriber to a replay-less broadcast channel
// must not be unmountable. See that module's header for the full story.
//
// This panel RENDERS D:4's already-classified, already-coalesced stream; it
// never classifies or coalesces itself (Decision 5). It never had an
// identity of its own (a singleton), so it always ignored its dockview
// props entirely -- which is what makes D:17 R4's re-home a pure host
// change: the right edge dock is retired and `ActivityPanel.tsx` (plain
// chrome) renders this component unchanged. The zero-arg signature stays
// assignable to dockview's own `FunctionComponent<IDockviewPanelProps>`
// (a component may ignore its props -- the same trick `EmptyWatermark`
// uses) for as long as the `activity-feed` registry name survives; R6
// removes that registration.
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

  // NOTE: this component deliberately owns NO subscription. Ingest lives in
  // `useActivityIngest()` at the app root (D:17 triage, QC W-1) because
  // D:17 R4's plain-chrome host UNMOUNTS this component when the rail's
  // Activity toggle collapses the panel -- the right edge dock it used to
  // live in never did. Everything below is a pure render of `feedStore`.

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
