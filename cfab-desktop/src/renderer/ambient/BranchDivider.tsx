// BranchDivider (RD d14-ambient-layer R1, component-catalog §9.1) -- the
// full-width rule drawn on an ACTUAL branch switch (D:4 R3's clean-reload
// boundary where `active_branch` changed). `ActivityFeed` decides WHEN to
// insert one -- only on a `store:reloaded` whose `branchChanged` is true, never
// on a routine same-branch `generation`-bump reload -- this component only
// renders it.
import { GitBranch } from 'lucide-react'

export interface BranchDividerProps {
  timestamp: number
}

export function BranchDivider({ timestamp }: BranchDividerProps) {
  const time = new Date(timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  return (
    <div className="cfab-feed-divider" role="separator" aria-label={`Branch switched at ${time}`}>
      <span className="cfab-feed-divider__line" aria-hidden="true" />
      <span className="cfab-feed-divider__label">
        <GitBranch size={12} aria-hidden="true" />
        branch switched
      </span>
      <span className="cfab-feed-divider__line" aria-hidden="true" />
    </div>
  )
}

export default BranchDivider
