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
