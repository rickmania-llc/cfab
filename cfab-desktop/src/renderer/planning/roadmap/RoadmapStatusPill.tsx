import { cx } from '../../components/shared/classNames'
import { roadmapStatusStyle } from '../../../shared/roadmap/roadmapStatus'
import './roadmap.css'

export interface RoadmapStatusPillProps {
  status: string
  className?: string
}

export function RoadmapStatusPill({ status, className }: RoadmapStatusPillProps) {
  const style = roadmapStatusStyle(status)
  return (
    <span
      className={cx('cfab-roadmap-pill', style.dimmed && 'cfab-roadmap-pill--dimmed', className)}
      style={{ color: `var(--cfab-${style.token})`, background: `var(--cfab-${style.token}-bg)` }}
    >
      {style.label}
    </span>
  )
}

export default RoadmapStatusPill
