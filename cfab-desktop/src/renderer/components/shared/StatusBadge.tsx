// StatusBadge + ProgressBadge (RD d8-shared-primitives R1; `statusConfig`
// extended with the session variants by R2 -- this commit). Relocated
// from `components/planning/StatusBadge.tsx` (re-implemented, never
// imported -- Port-Source Facts) into this shared module: `StatusBadge` and
// `ProgressBadge` are consumed far beyond planning (knowledge staleness,
// factory runs, the D:7 chrome status bar), so the planning-folder home was
// wrong (R1). Behavior-preserving move -- same props, same `statusConfig`
// keys/labels/icons, same "feature+complete -> 'Planned'" relabel, same
// fallback-to-neutral-pill degrade-gracefully behavior already present in
// the port.
//
// The source's Tailwind utility classes (`text-status-*`/`bg-status-*-bg`)
// don't exist in this scaffold (pre-flight finding: no Tailwind here) --
// ported onto the oklch custom-property tokens in `tokens.css` + the
// `.cfab-badge*`/`.cfab-progress-badge*` classes in `shared.css`
// instead, preserving every visual state (icon, spin-on-active-status,
// hover-when-clickable).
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

/** Entity types a StatusBadge's `type` prop distinguishes (port contract, R1). Session status rendering (R2) doesn't need its own `type` value -- the `status` string alone (`running`/`waiting-for-input`/`idle`) is enough to key `statusConfig`. */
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
  /** An oklch custom-property reference (e.g. `var(--cfab-status-active)`), never a raw hex/ad-hoc color (cross-cutting: "style from the oklch token set only"). */
  color: string
  bgColor: string
  icon: LucideIcon
}

/**
 * The entity-type x status matrix (catalog 3.1). Keys carried verbatim from
 * the verified port source (Port-Source Facts) -- `dev_frd` (purple
 * planning) and `completed_with_findings` (amber factory) both survive this
 * relocation unmodified, per R2's explicit callout. `waiting-for-input` and
 * `idle` (R2) are the only two genuinely NEW keys: `waiting-for-input` is
 * the first hyphenated key in this config (no hyphenated keys existed in
 * the port), the warning family, and deliberately the most saturated/most
 * urgent-reading status of all (the D:9 agents rows / D:7 chrome session
 * affordance / D:15 Command Center tiles all key off it to flag a session
 * needing attention); `idle` reuses the existing -neutral family verbatim
 * (a muted/neutral treatment -- no new hue needed). `running` already
 * existed (green/active) and doubles as the session `running` treatment --
 * no new entry for it.
 */
// `statusConfig` is deliberately co-located with StatusBadge and re-exported
// from the frozen module barrel (index.ts) as part of D:8's public surface --
// relocating it purely to satisfy fast-refresh would churn that surface for a
// dev-experience-only rule. Knowingly suppressed per QC triage guidance.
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

  // Session statuses (R2 -- the only two genuinely new keys)
  'waiting-for-input': {
    label: 'Waiting for input',
    color: 'var(--cfab-status-waiting)',
    bgColor: 'var(--cfab-status-waiting-bg)',
    icon: AlertTriangle
  },
  idle: {
    label: 'Idle',
    color: 'var(--cfab-status-neutral)',
    bgColor: 'var(--cfab-status-neutral-bg)',
    icon: PauseCircle
  },
  // R-I2 (d16-desktop-punch-list, D:15 F4 / D:8 gap): a dead session (its
  // `SessionState`, `shared/ipc.ts`) previously had no distinct variant --
  // unknown statuses fall to `NEUTRAL_FALLBACK` below, indistinguishable
  // from a genuinely unrecognized status string. `Square` (a stop-icon
  // convention) + the muted-foreground color (distinct from `idle`'s
  // neutral-family PauseCircle, distinct from `failed`'s error-red XCircle)
  // makes a dead Command Center tile visually identifiable at a glance.
  exited: {
    label: 'Exited',
    color: 'var(--cfab-muted-foreground)',
    bgColor: 'var(--cfab-status-neutral-bg)',
    icon: Square
  }
}

/** Statuses that spin their icon (port behavior, carried verbatim). */
const SPIN_STATUSES = new Set(['researching', 'in_progress', 'running'])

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
  // Degrade gracefully: an unrecognized status never crashes -- it falls
  // back to a neutral pill labeled with the raw status string (port
  // behavior, preserved verbatim).
  const config = statusConfig[status] ?? { ...NEUTRAL_FALLBACK, label: status }

  // Features with status "complete" display as "Planned" (plans are done,
  // not yet executed) -- port behavior, preserved verbatim.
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

/** Solid fill for a complete bar; a 60%-alpha `color-mix` over the same token for an in-progress bar (the port's own `/60` Tailwind opacity modifier, ported onto CSS's native `color-mix()`). */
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
