// What a list or panel shows when it has nothing: an icon, a message and an optional hint and action.
import type { ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import { cx } from './classNames'

export interface EmptyStateProps {
  icon?: LucideIcon
  message: string
  hint?: string
  className?: string
  /** A button below the hint that fills the empty state in place. */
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
