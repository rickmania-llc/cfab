// StalenessBadge (RD d10-knowledge-panels R1 -- "knowledge-specific, built
// here, not a D:8 primitive"). Re-homes onto the navigator's ProjectRow (R1)
// and the project-overview header (R2). Renders `StalenessResponse.status`
// (`up_to_date`/`stale`/`broken`/`unknown`) + `commits_behind` when known.
// Deliberately its own small component rather than D:8's `StatusBadge` --
// staleness is a distinct status vocabulary from the epic/quest/feature/
// factory-run matrix `statusConfig` owns, and the RD is explicit this badge
// is not a shared primitive.
import { AlertTriangle, CheckCircle2, CircleDashed, HelpCircle, XCircle, type LucideIcon } from 'lucide-react'
import type { StalenessResponse, StalenessStatus } from '../../shared/types/knowledge'
import { cx } from '../components/shared/classNames'
import './knowledge.css'

interface StalenessVisual {
  label: string
  icon: LucideIcon
  colorVar: string
  bgVar: string
}

const STALENESS_VISUALS: Record<StalenessStatus, StalenessVisual> = {
  up_to_date: {
    label: 'Up to date',
    icon: CheckCircle2,
    colorVar: 'var(--cfab-status-success)',
    bgVar: 'var(--cfab-status-success-bg)'
  },
  stale: {
    label: 'Stale',
    icon: AlertTriangle,
    colorVar: 'var(--cfab-status-warning)',
    bgVar: 'var(--cfab-status-warning-bg)'
  },
  broken: {
    label: 'Broken',
    icon: XCircle,
    colorVar: 'var(--cfab-status-error)',
    bgVar: 'var(--cfab-status-error-bg)'
  },
  unknown: {
    label: 'Unknown',
    icon: HelpCircle,
    colorVar: 'var(--cfab-status-neutral)',
    bgVar: 'var(--cfab-status-neutral-bg)'
  },
  not_indexed: {
    label: 'Not indexed',
    icon: CircleDashed,
    colorVar: 'var(--cfab-status-neutral)',
    bgVar: 'var(--cfab-status-neutral-bg)'
  }
}

export interface StalenessBadgeProps {
  staleness: StalenessResponse | null | undefined
  isLoading?: boolean
  className?: string
}

export function StalenessBadge({ staleness, isLoading, className }: StalenessBadgeProps) {
  if (isLoading && !staleness) {
    return <span className={cx('cfab-staleness-badge', 'cfab-staleness-badge--loading', className)} aria-hidden="true" />
  }
  if (!staleness) return null

  const visual = STALENESS_VISUALS[staleness.status]
  const Icon = visual.icon
  const title =
    staleness.status === 'stale' && staleness.commits_behind != null
      ? `${visual.label} (${staleness.commits_behind} commit${staleness.commits_behind === 1 ? '' : 's'} behind)`
      : staleness.error ?? visual.label

  return (
    <span
      className={cx('cfab-staleness-badge', className)}
      style={{ color: visual.colorVar, background: visual.bgVar }}
      title={title}
    >
      <Icon size={11} aria-hidden="true" />
      {staleness.status === 'stale' && staleness.commits_behind != null ? (
        <span>{staleness.commits_behind}</span>
      ) : (
        <span>{visual.label}</span>
      )}
    </span>
  )
}

export default StalenessBadge
