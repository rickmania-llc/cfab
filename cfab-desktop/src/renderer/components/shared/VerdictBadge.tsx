// QC, triage and test verdict badges; a value outside a kind's known set renders neutral and raw.
import { cx } from './classNames'

export type VerdictKind = 'qc' | 'triage' | 'test'

type Tone = 'success' | 'warning' | 'error' | 'neutral'

interface KnownVerdict {
  tone: Tone
  text: string
}

const KNOWN: Record<VerdictKind, Record<string, KnownVerdict>> = {
  qc: {
    clean: { tone: 'success', text: 'clean' },
    warnings: { tone: 'warning', text: 'warnings' },
    blockers: { tone: 'error', text: 'blockers' }
  },
  triage: {
    clean: { tone: 'success', text: 'clean' },
    partial: { tone: 'warning', text: 'partial' },
    unresolved: { tone: 'error', text: 'unresolved' }
  },
  test: {
    pass: { tone: 'success', text: 'pass' },
    fixed: { tone: 'success', text: 'pass after fixes' },
    failing: { tone: 'error', text: 'failing' },
    not_run: { tone: 'warning', text: 'not run' },
    'n/a': { tone: 'neutral', text: 'n/a' }
  }
}

const PREFIX: Record<VerdictKind, string> = { qc: 'QC', triage: 'Triage', test: 'Tests' }

export interface VerdictBadgeProps {
  kind: VerdictKind
  value: string
  /** Shown as a subtitle beside the badge and as its tooltip. */
  reason?: string | null
  className?: string
}

export function VerdictBadge({ kind, value, reason, className }: VerdictBadgeProps) {
  const known = Object.hasOwn(KNOWN[kind], value) ? KNOWN[kind][value] : undefined
  const tone: Tone = known?.tone ?? 'neutral'
  const text = `${PREFIX[kind]}: ${known ? known.text : `unknown (${value})`}`
  const badge = (
    <span className={cx('cfab-mini-badge', `cfab-mini-badge--${tone}`)} title={reason ?? undefined}>
      {text}
    </span>
  )
  if (!reason) return className ? <span className={className}>{badge}</span> : badge
  return (
    <span className={cx('cfab-verdict-badge', className)} title={reason}>
      {badge}
      <span className="cfab-verdict-badge__reason">{reason}</span>
    </span>
  )
}

export default VerdictBadge
