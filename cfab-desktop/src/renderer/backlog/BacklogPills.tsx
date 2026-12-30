import { Bug, CircleHelp, ShieldAlert, Wrench } from 'lucide-react'
import { cx } from '../components/shared/classNames'
import { capital } from '../../shared/backlog/backlogRows'

const ICONS = { bug: Bug, fix: Wrench, vulnerability: ShieldAlert } as const

export function ImpactPill({ impact, text }: { impact: string; text?: string }) {
  return <span className={cx('cfab-backlog-pill', `cfab-backlog-pill--${impact}`)}>{text ?? capital(impact)}</span>
}

export function StatePill({ state }: { state: string }) {
  return <span className={cx('cfab-backlog-pill', `cfab-backlog-pill--${state}`)}>{capital(state)}</span>
}

export function TypeWord({ type, unsure = null }: { type: string; unsure?: string | null }) {
  const Icon = ICONS[type as keyof typeof ICONS] ?? Bug
  return (
    <span className="cfab-backlog-type">
      <Icon size={13} className={cx(type === 'vulnerability' && 'cfab-backlog-type__risk')} aria-hidden="true" />
      {capital(type)}
      {unsure && <span className="cfab-backlog-type__unsure" title={unsure} role="img" aria-label={unsure}><CircleHelp size={12} aria-hidden="true" /></span>}
    </span>
  )
}
