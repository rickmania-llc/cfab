// The run's pipeline as steps: Init, Stub author, Execute, QC, Triage and Testing, with skips and their reasons.
// Runs recorded without the stub author and testing phases show four steps.
import {
  AlertTriangle,
  Ban,
  CheckCircle,
  Circle,
  CircleDashed,
  CircleHelp,
  Loader2,
  PauseCircle,
  XCircle,
  type LucideIcon
} from 'lucide-react'
import { isKnownPhase, runSteps, type StepIcon, type StepKey, type StepTone } from '../../shared/runSteps'
import { useFactoryStore } from './factoryStore'
import { cx } from '../components/shared/classNames'
import './runMonitor.css'

interface TimelineStep {
  key: StepKey | 'unknown'
  label: string
  tone: StepTone
  icon: LucideIcon
  note?: string
  passed: boolean
}

const STEP_LABELS: Record<StepKey, string> = {
  init: 'Init',
  stub_author: 'Stub author',
  execute: 'Execute',
  qc: 'QC',
  triage: 'Triage',
  testing: 'Testing'
}

const STEP_ICONS: Record<StepIcon, LucideIcon> = {
  success: CheckCircle,
  warning: AlertTriangle,
  error: XCircle,
  active: Loader2,
  future: Circle,
  skipped: CircleDashed,
  waiting: PauseCircle,
  neutral: CircleDashed,
  ban: Ban,
  circle: Circle
}

export interface PhaseTimelineProps {
  runId: string
}

export function PhaseTimeline({ runId }: PhaseTimelineProps) {
  const run = useFactoryStore((state) => state.runs[runId])
  if (!run || !run.phase) return null

  const steps = runSteps(run).map((step) => ({ ...step, label: STEP_LABELS[step.key], icon: STEP_ICONS[step.icon] }))
  const items: TimelineStep[] = isKnownPhase(run.phase)
    ? steps
    : [...steps, { key: 'unknown', label: run.phase, tone: 'neutral', icon: CircleHelp, passed: false, note: 'Unrecognised phase' }]

  return (
    <div className="cfab-phase-timeline">
      {items.map((entry, index) => {
        const Icon = entry.icon
        return (
          <div key={entry.key} className="cfab-phase-timeline__step">
            <div
              className="cfab-phase-timeline__indicator"
              title={entry.key === 'unknown' ? `The run reports phase "${entry.label}", which this app does not know` : undefined}
            >
              <div
                className={cx(
                  'cfab-phase-timeline__circle',
                  `cfab-phase-timeline__circle--${entry.tone}`,
                  entry.key === 'unknown' && 'cfab-phase-timeline__circle--indeterminate'
                )}
              >
                <Icon
                  size={16}
                  className={cx(`cfab-phase-timeline__icon--${entry.tone}`, entry.tone === 'active' && 'cfab-spin')}
                />
              </div>
              <span className={cx('cfab-phase-timeline__label', `cfab-phase-timeline__label--${entry.tone}`)}>
                {entry.label}
              </span>
              {entry.note && (
                <span className="cfab-phase-timeline__note" title={entry.note}>
                  {entry.note}
                </span>
              )}
            </div>

            {index < items.length - 1 && (
              <div
                className={cx(
                  'cfab-phase-timeline__connector',
                  entry.passed && `cfab-phase-timeline__connector--${entry.tone === 'warning' ? 'warning' : 'success'}`
                )}
              />
            )}
          </div>
        )
      })}
    </div>
  )
}

export default PhaseTimeline
