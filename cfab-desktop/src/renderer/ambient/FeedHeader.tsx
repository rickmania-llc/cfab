// FeedHeader (RD d14-ambient-layer R1, component-catalog §9.1) -- "Activity"
// title + the Knowledge/Planning/Factory/Branch domain filter chips (a
// client-side view over the already-subscribed buffer, never a re-subscribe)
// + the FollowMode toggle + the pause control.
import { Compass, Factory as FactoryIcon, GitBranch, Layers, Pause, Play } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { ALL_FEED_DOMAINS, type FeedDomain } from './feedStore'

const DOMAIN_ICONS: Record<FeedDomain, LucideIcon> = {
  knowledge: Layers,
  planning: Compass,
  factory: FactoryIcon,
  branch: GitBranch
}

const DOMAIN_LABELS: Record<FeedDomain, string> = {
  knowledge: 'Knowledge',
  planning: 'Planning',
  factory: 'Factory',
  branch: 'Branch'
}

export interface FeedHeaderProps {
  activeFilters: ReadonlySet<FeedDomain>
  onToggleFilter: (domain: FeedDomain) => void
  followMode: boolean
  onToggleFollowMode: () => void
  paused: boolean
  onTogglePaused: () => void
  pendingCount: number
}

export function FeedHeader({
  activeFilters,
  onToggleFilter,
  followMode,
  onToggleFollowMode,
  paused,
  onTogglePaused,
  pendingCount
}: FeedHeaderProps) {
  return (
    <div className="cfab-feed-header">
      <div className="cfab-feed-header__row">
        <span className="cfab-feed-header__title">Activity</span>
        <div className="cfab-feed-header__actions">
          <button
            type="button"
            className={
              'cfab-feed-header__toggle' + (followMode ? ' cfab-feed-header__toggle--active' : '')
            }
            aria-pressed={followMode}
            title="Follow mode -- auto-open the newest artifact"
            aria-label="Toggle follow mode"
            onClick={onToggleFollowMode}
          >
            Follow
          </button>
          <button
            type="button"
            className={
              'cfab-feed-header__toggle' + (paused ? ' cfab-feed-header__toggle--active' : '')
            }
            aria-pressed={paused}
            title={paused ? 'Resume the activity feed' : 'Pause the activity feed'}
            aria-label={paused ? 'Resume feed' : 'Pause feed'}
            onClick={onTogglePaused}
          >
            {paused ? <Play size={12} /> : <Pause size={12} />}
          </button>
        </div>
      </div>
      <div className="cfab-feed-header__chips" role="group" aria-label="Filter by domain">
        {ALL_FEED_DOMAINS.map((domain) => {
          const Icon = DOMAIN_ICONS[domain]
          const active = activeFilters.has(domain)
          return (
            <button
              key={domain}
              type="button"
              className={'cfab-feed-chip' + (active ? ' cfab-feed-chip--active' : '')}
              aria-pressed={active}
              onClick={() => onToggleFilter(domain)}
            >
              <Icon size={11} aria-hidden="true" />
              {DOMAIN_LABELS[domain]}
            </button>
          )
        })}
      </div>
      {paused && (
        <div className="cfab-feed-paused-banner" role="status">
          Paused — {pendingCount} new event{pendingCount === 1 ? '' : 's'}
        </div>
      )}
    </div>
  )
}

export default FeedHeader
