// EmptyState (RD d8-shared-primitives R1). Lifted from two inline
// `text-center py-12` blocks -- `components/knowledge/ProjectGrid.tsx`
// (~L10-17, "No projects found." + its indexing hint) and
// `components/planning/EpicList.tsx` (a second inline empty-state, "No
// epics found") -- into one component that ADDS the icon slot catalog 3.6
// requires (neither inline source had one): a centered, muted icon + a
// primary line + an optional secondary hint. A consumer gates rendering
// this on `exists:false` (D:3's `{path, content, exists}` read result) or
// an empty list, whichever applies.
import type { ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import { cx } from './classNames'

export interface EmptyStateProps {
  /** The centered ~50%-muted icon (catalog 3.6) -- omitted renders just the two text lines. */
  icon?: LucideIcon
  /** The primary line (e.g. "No projects found"). */
  message: string
  /** The secondary hint line (e.g. "Run /cfab-index to see it here"). */
  hint?: string
  className?: string
  /**
   * Optional action slot (R-I5, d16-desktop-punch-list) -- e.g. a "+ New
   * session" button rendered below the hint, for an empty state a
   * one-click affordance can resolve in place (rather than only pointing
   * elsewhere in the UI). Omitted renders exactly as before this addition
   * (backward-compatible with every existing `EmptyState` consumer).
   */
  action?: ReactNode
}

export function EmptyState({ icon: Icon, message, hint, className, action }: EmptyStateProps) {
  return (
    <div className={cx('cfab-empty-state', className)}>
      {Icon && <Icon size={40} className="cfab-empty-state__icon" aria-hidden="true" />}
      <p className="cfab-empty-state__message">{message}</p>
      {hint && <p className="cfab-empty-state__hint">{hint}</p>}
      {action && <div className="cfab-empty-state__action">{action}</div>}
    </div>
  )
}

export default EmptyState
