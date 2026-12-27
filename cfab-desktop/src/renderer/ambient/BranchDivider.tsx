// Marks a real branch switch, not a reload on the same branch.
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
