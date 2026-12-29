// Status pill and progress bar.
import type { KeyboardEvent } from 'react'
import {
  AlertTriangle,
  Archive,
  Ban,
  CheckCircle,
  Circle,
  CircleDashed,
  Clock,
  FileText,
  Loader2,
  PauseCircle,
  PlayCircle,
  Rocket,
  Square,
  Target,
  XCircle,
  type LucideIcon
} from 'lucide-react'
import { cx } from './classNames'

/** The looks of a bot need no `type`. */
export type StatusBadgeEntityType = 'epic' | 'quest' | 'feature' | 'shard' | 'rd' | 'plan'

export interface StatusBadgeProps {
  status: string
  type?: StatusBadgeEntityType
  className?: string
  showIcon?: boolean
  onClick?: () => void
  clickable?: boolean
  /** Replaces the configured label, e.g. "Unknown (bogus)" for a status the app does not know. */
  label?: string
}

interface StatusConfigEntry {
  label: string
  /** A `var(--cfab-*)` token, not a raw colour. */
  color: string
  bgColor: string
  icon: LucideIcon
}

/** `waiting` is meant to look the most urgent: it flags a session that needs the user. */
// Exported beside the component, which fast refresh does not like.
// eslint-disable-next-line react-refresh/only-export-components
export const statusConfig: Record<string, StatusConfigEntry> = {
  // Epic statuses
  active: { label: 'Active', color: 'var(--cfab-status-active)', bgColor: 'var(--cfab-status-active-bg)', icon: Circle },
  complete: { label: 'Complete', color: 'var(--cfab-status-success)', bgColor: 'var(--cfab-status-success-bg)', icon: CheckCircle },
  archived: { label: 'Archived', color: 'var(--cfab-status-neutral)', bgColor: 'var(--cfab-status-neutral-bg)', icon: Archive },

  // Quest statuses
  pending: { label: 'Pending', color: 'var(--cfab-status-neutral)', bgColor: 'var(--cfab-status-neutral-bg)', icon: Circle },
  researching: { label: 'Researching', color: 'var(--cfab-status-active)', bgColor: 'var(--cfab-status-active-bg)', icon: Loader2 },

  // Feature statuses
  draft: { label: 'Draft', color: 'var(--cfab-status-neutral)', bgColor: 'var(--cfab-status-neutral-bg)', icon: FileText },
  defined: { label: 'Defined', color: 'var(--cfab-status-neutral)', bgColor: 'var(--cfab-status-neutral-bg)', icon: FileText },
  ready: { label: 'Ready', color: 'var(--cfab-status-active)', bgColor: 'var(--cfab-status-active-bg)', icon: Target },
  rds_complete: { label: 'RDs Complete', color: 'var(--cfab-status-milestone)', bgColor: 'var(--cfab-status-milestone-bg)', icon: Clock },
  planning: { label: 'Planning', color: 'var(--cfab-status-planning)', bgColor: 'var(--cfab-status-planning-bg)', icon: PlayCircle },
  executed: { label: 'Executed', color: 'var(--cfab-status-executed)', bgColor: 'var(--cfab-status-executed-bg)', icon: Rocket },
  dev_frd: { label: 'Dev FRD', color: 'var(--cfab-status-dev-frd)', bgColor: 'var(--cfab-status-dev-frd-bg)', icon: FileText },

  // Shard statuses
  in_progress: { label: 'In Progress', color: 'var(--cfab-status-active)', bgColor: 'var(--cfab-status-active-bg)', icon: Loader2 },

  // Factory run statuses
  running: { label: 'Running', color: 'var(--cfab-status-active)', bgColor: 'var(--cfab-status-active-bg)', icon: Loader2 },
  completed: { label: 'Completed', color: 'var(--cfab-status-success)', bgColor: 'var(--cfab-status-success-bg)', icon: CheckCircle },
  completed_with_findings: { label: 'Findings', color: 'var(--cfab-status-warning)', bgColor: 'var(--cfab-status-warning-bg)', icon: AlertTriangle },
  failed: { label: 'Failed', color: 'var(--cfab-status-error)', bgColor: 'var(--cfab-status-error-bg)', icon: XCircle },
  cancelled: { label: 'Cancelled', color: 'var(--cfab-status-warning)', bgColor: 'var(--cfab-status-warning-bg)', icon: Ban },
  paused: { label: 'Paused', color: 'var(--cfab-status-waiting)', bgColor: 'var(--cfab-status-waiting-bg)', icon: PauseCircle },
  unknown: { label: 'Unknown', color: 'var(--cfab-status-neutral)', bgColor: 'var(--cfab-status-neutral-bg)', icon: CircleDashed },

  // Looks of a bot
  working: { label: 'Working', color: 'var(--cfab-status-active)', bgColor: 'var(--cfab-status-active-bg)', icon: Loader2 },
  waiting: {
    label: 'Waiting',
    color: 'var(--cfab-status-waiting)',
    bgColor: 'var(--cfab-status-waiting-bg)',
    icon: AlertTriangle
  },
  finished: { label: 'Finished', color: 'var(--cfab-status-success)', bgColor: 'var(--cfab-status-success-bg)', icon: CheckCircle },
  resting: {
    label: 'Resting',
    color: 'var(--cfab-status-neutral)',
    bgColor: 'var(--cfab-status-neutral-bg)',
    icon: PauseCircle
  },
  'not-connected': {
    label: 'Not connected',
    color: 'var(--cfab-muted-foreground)',
    bgColor: 'var(--cfab-status-neutral-bg)',
    icon: Ban
  },
  stopped: { label: 'Stopped', color: 'var(--cfab-status-error)', bgColor: 'var(--cfab-status-error-bg)', icon: XCircle },
  ended: {
    label: 'Ended',
    color: 'var(--cfab-muted-foreground)',
    bgColor: 'var(--cfab-status-neutral-bg)',
    icon: Square
  }
}

const SPIN_STATUSES = new Set(['researching', 'in_progress', 'running', 'working'])

const NEUTRAL_FALLBACK: StatusConfigEntry = {
  label: '',
  color: 'var(--cfab-status-neutral)',
  bgColor: 'var(--cfab-status-neutral-bg)',
  icon: Circle
}

export function StatusBadge({
  status,
  type,
  className,
  showIcon = true,
  onClick,
  clickable = false,
  label: labelOverride
}: StatusBadgeProps) {
  // An unrecognized status becomes a neutral pill with the raw string.
  const config = statusConfig[status] ?? { ...NEUTRAL_FALLBACK, label: status }

  // A complete feature is planned but not yet executed.
  const label = labelOverride ?? (type === 'feature' && status === 'complete' ? 'Planned' : config.label)
  const Icon = config.icon
  const isClickable = clickable || Boolean(onClick)

  function handleKeyDown(event: KeyboardEvent<HTMLSpanElement>): void {
    if (event.key === 'Enter') onClick?.()
  }

  function handleClick(): void {
    onClick?.()
  }

  return (
    <span
      onClick={isClickable ? handleClick : undefined}
      className={cx('cfab-badge', isClickable && 'cfab-badge--clickable', className)}
      style={{ color: config.color, background: config.bgColor }}
      role={isClickable ? 'button' : undefined}
      tabIndex={isClickable ? 0 : undefined}
      onKeyDown={isClickable ? handleKeyDown : undefined}
    >
      {showIcon && (
        <Icon size={12} className={SPIN_STATUSES.has(status) ? 'cfab-spin' : undefined} />
      )}
      {label}
    </span>
  )
}

export interface ProgressBadgeProps {
  current: number
  total: number
  label?: string
  className?: string
  variant?: 'default' | 'executed' | 'dev_frd'
}

/** Executed and dev FRD bars are 60% opaque until complete; the default bar changes colour instead. */
function progressBarColor(variant: 'default' | 'executed' | 'dev_frd', isComplete: boolean): string {
  if (variant === 'executed') {
    return isComplete
      ? 'var(--cfab-status-executed)'
      : 'color-mix(in oklch, var(--cfab-status-executed) 60%, transparent)'
  }
  if (variant === 'dev_frd') {
    return isComplete
      ? 'var(--cfab-status-dev-frd)'
      : 'color-mix(in oklch, var(--cfab-status-dev-frd) 60%, transparent)'
  }
  return isComplete ? 'var(--cfab-status-success)' : 'var(--cfab-primary)'
}

export function ProgressBadge({ current, total, label, className, variant = 'default' }: ProgressBadgeProps) {
  const percentage = total > 0 ? (current / total) * 100 : 0
  const isComplete = current === total && total > 0

  return (
    <div className={cx('cfab-progress-badge', className)}>
      {label && <span className="cfab-progress-badge__label">{label}</span>}
      <div className="cfab-progress-badge__track">
        <div
          className="cfab-progress-badge__fill"
          style={{ width: `${percentage}%`, background: progressBarColor(variant, isComplete) }}
        />
      </div>
      <span className="cfab-progress-badge__count">
        {current}/{total}
      </span>
    </div>
  )
}

export default StatusBadge
