// RunningAgentIndicator (RD d11-planning-panels R1/R2; extracted -- the
// port's `EpicCard.tsx` L107-121 inline `<div>` (Bot icon + ping + count) is
// pulled out into its own small component here so EpicRow (R1) and EpicCard
// (R2) share one visual, both fed the SAME `sessions.list()`-derived count
// (`planningSessions.ts`) rather than each re-deriving the badge). The
// visual survives verbatim from the port; only the data source changed
// (severance item 2 -- re-sourced from `sessions.list()`, never the retired
// agent store).
import { Bot, type LucideIcon } from 'lucide-react'
import { cx } from '../components/shared/classNames'
import './planning.css'

export interface RunningAgentIndicatorProps {
  count: number
  className?: string
  icon?: LucideIcon
  title?: string
  hideCount?: boolean
}

export function RunningAgentIndicator({ count, className, icon: Icon = Bot, title, hideCount = false }: RunningAgentIndicatorProps) {
  if (count <= 0) return null

  return (
    <span
      className={cx('cfab-running-agent-indicator', className)}
      title={title ?? `${count} agent session${count === 1 ? '' : 's'} running`}
    >
      <span className="cfab-running-agent-indicator__ping" aria-hidden="true" />
      <Icon size={11} aria-hidden="true" />
      {!hideCount && <span>{count}</span>}
    </span>
  )
}

export default RunningAgentIndicator
