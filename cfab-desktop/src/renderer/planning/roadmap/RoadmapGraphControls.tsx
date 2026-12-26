import { Eye, EyeOff, Factory, Flag } from 'lucide-react'
import type { RoadmapLane } from '../../../shared/types/roadmap'
import { ROADMAP_STATUSES } from '../../../shared/roadmap/roadmapStatus'
import { cx } from '../../components/shared/classNames'
import { RoadmapStatusPill } from './RoadmapStatusPill'
import './roadmap.css'

export interface RoadmapGraphControlsProps {
  lanes: readonly RoadmapLane[]
  hiddenLanes: readonly string[]
  landedCollapsed: boolean
  onHiddenLanesChange: (hiddenLanes: string[]) => void
  onLandedCollapsedChange: (landedCollapsed: boolean) => void
}

export function RoadmapGraphControls({ lanes, hiddenLanes, landedCollapsed, onHiddenLanesChange, onLandedCollapsedChange }: RoadmapGraphControlsProps) {
  function toggleLane(id: string): void {
    onHiddenLanesChange(hiddenLanes.includes(id) ? hiddenLanes.filter((lane) => lane !== id) : [...hiddenLanes, id])
  }

  return (
    <div className="cfab-roadmap-controls">
      <div className="cfab-roadmap-controls__toggles" role="group" aria-label="Lanes and columns">
        {[...lanes].sort((a, b) => a.index - b.index).map((lane) => {
          const hidden = hiddenLanes.includes(lane.id)
          return (
            <button
              key={lane.id}
              type="button"
              className={cx('cfab-roadmap-toggle', hidden && 'cfab-roadmap-toggle--off')}
              aria-pressed={!hidden}
              title={hidden ? `Show the ${lane.name} lane` : `Hide the ${lane.name} lane`}
              onClick={() => toggleLane(lane.id)}
            >
              {hidden ? <EyeOff size={12} aria-hidden="true" /> : <Eye size={12} aria-hidden="true" />} {lane.name}
            </button>
          )
        })}
        {/* No aria-pressed here, unlike the lanes: the label already names the action, and both would announce "Collapse Landed, pressed". */}
        <button
          type="button"
          className={cx('cfab-roadmap-toggle', landedCollapsed && 'cfab-roadmap-toggle--off')}
          title={landedCollapsed ? 'Expand the Landed column' : 'Collapse the Landed column'}
          onClick={() => onLandedCollapsedChange(!landedCollapsed)}
        >
          {landedCollapsed ? 'Expand Landed' : 'Collapse Landed'}
        </button>
      </div>
      <div className="cfab-roadmap-legend" aria-label="Legend">
        {ROADMAP_STATUSES.map((status) => (
          <RoadmapStatusPill key={status} status={status} />
        ))}
        <span className="cfab-roadmap-legend__item">
          <span className="cfab-roadmap-legend__box" /> feature
        </span>
        <span className="cfab-roadmap-legend__item">
          <span className="cfab-roadmap-legend__box cfab-roadmap-legend__box--stub" /> stub
        </span>
        <span className="cfab-roadmap-legend__item">
          <svg width={24} height={8} aria-hidden="true">
            <line x1={0} y1={4} x2={24} y2={4} className="cfab-roadmap-edge" />
          </svg>
          depends on
        </span>
        <span className="cfab-roadmap-legend__item">
          <svg width={24} height={8} aria-hidden="true">
            <line x1={0} y1={4} x2={24} y2={4} className="cfab-roadmap-edge cfab-roadmap-edge--soft" />
          </svg>
          soft
        </span>
        <span className="cfab-roadmap-legend__item cfab-roadmap-card__asks">
          <Flag size={12} aria-hidden="true" /> waiting on you
        </span>
        <span className="cfab-roadmap-legend__item cfab-roadmap-legend__run">
          <svg width={12} height={12} className="cfab-roadmap-node__run" aria-hidden="true">
            <circle cx={6} cy={6} r={4} className="cfab-running-agent-indicator__ping" />
            <Factory x={0} y={0} width={12} height={12} />
          </svg>
          factory run
        </span>
      </div>
    </div>
  )
}

export default RoadmapGraphControls
