// The run's pipeline as steps: Init, Stub author, Execute, QC, Triage and Testing, with skips and their reasons.
// Runs from before the stub author and testing phases keep the original four steps.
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
import type { RunState } from '../../shared/types/factory'
import { isLegacyRun, isPaused, isTerminal, runStatusGroup } from '../../shared/runStatus'
import { useFactoryStore } from './factoryStore'
import { cx } from '../components/shared/classNames'
import './runMonitor.css'

type StepKey = 'init' | 'stub_author' | 'execute' | 'qc' | 'triage' | 'testing'
type Tone = 'success' | 'warning' | 'error' | 'active' | 'future' | 'skipped' | 'waiting' | 'neutral'

interface TimelineStep {
  key: StepKey | 'unknown'
  label: string
  tone: Tone
  icon: LucideIcon
  spin?: boolean
  note?: string
  /** Whether the connector after this step is filled. */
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

const VERDICT_TONES: Record<string, Tone> = {
  pass: 'success',
  fixed: 'success',
  failing: 'error',
  not_run: 'warning',
  'n/a': 'neutral'
}

const TONE_ICONS: Record<Tone, LucideIcon> = {
  success: CheckCircle,
  warning: AlertTriangle,
  error: XCircle,
  active: Loader2,
  future: Circle,
  skipped: CircleDashed,
  waiting: PauseCircle,
  neutral: CircleDashed
}

function humanise(reason: string | null | undefined): string | undefined {
  return reason ? reason.replace(/_/g, ' ') : undefined
}

function stubAuthorPending(run: RunState): boolean {
  return run.test_contract === null || run.test_contract.status === null
}

/** The index of the step the phase points at; `steps.length` once everything is done; `null` for an unknown phase. */
function phasePosition(run: RunState, steps: readonly StepKey[]): number | null {
  const at = (key: StepKey): number => steps.indexOf(key)
  switch (run.phase) {
    case 'init':
    case 'initialized':
      return at('init')
    case 'execute':
    case 'executing':
      return steps.includes('stub_author') && stubAuthorPending(run) ? at('stub_author') : at('execute')
    case 'qc':
      return at('qc')
    case 'triage':
    case 'triaging':
      return at('triage')
    case 'testing':
      return steps.includes('testing') ? at('testing') : steps.length
    case 'complete':
    case 'completed':
      return steps.length
    default:
      return null
  }
}

function step(key: StepKey, tone: Tone, passed: boolean, note?: string, icon?: LucideIcon): TimelineStep {
  return { key, label: STEP_LABELS[key], tone, icon: icon ?? TONE_ICONS[tone], spin: tone === 'active', note, passed }
}

// A failed or cancelled run stops on its current step; an unknown status is never shown as either.
function currentStep(key: StepKey, status: string): TimelineStep {
  if (status === 'failed') return step(key, 'error', false)
  if (status === 'cancelled') return step(key, 'warning', false, undefined, Ban)
  if (status === 'unknown') return step(key, 'neutral', false, undefined, Circle)
  return step(key, 'active', false)
}

function stubAuthorStep(run: RunState, done: boolean, passed: boolean): TimelineStep | null {
  const contract = run.test_contract
  if (contract?.status === 'not_applicable') return step('stub_author', 'skipped', passed, humanise(contract.reason))
  if (!done) return null
  if (contract?.status === 'unavailable') return step('stub_author', 'warning', passed, humanise(contract.reason))
  return null
}

function testingStep(run: RunState): TimelineStep {
  if (run.testing === null && (run.test_status === 'n/a' || run.test_status === 'not_run')) {
    return step('testing', 'skipped', false, run.test_status_reason ?? undefined)
  }
  if (run.testing === null && run.test_status === null) return step('testing', 'neutral', false, 'Not recorded')
  const tone: Tone =
    run.test_status && Object.hasOwn(VERDICT_TONES, run.test_status) ? VERDICT_TONES[run.test_status] : 'neutral'
  return step('testing', tone, false, run.test_status_reason ?? undefined)
}

const KNOWN_PHASES: ReadonlySet<string> = new Set([
  'init',
  'initialized',
  'execute',
  'executing',
  'qc',
  'triage',
  'triaging',
  'testing',
  'complete',
  'completed'
])

function isKnownPhase(phase: string): boolean {
  return KNOWN_PHASES.has(phase)
}

// The first pipeline's runs keep the four steps and their exact states.
function legacySteps(run: RunState, keys: readonly StepKey[]): TimelineStep[] {
  const position = phasePosition(run, keys) ?? 0
  const doneTone: Tone = run.status === 'completed_with_findings' ? 'warning' : 'success'
  return keys.map((key, index) => {
    if (index < position) return step(key, doneTone, true)
    if (index === position) return currentStep(key, run.status)
    return step(key, 'future', false)
  })
}

function buildTimeline(run: RunState): TimelineStep[] {
  const extended = !isLegacyRun(run)
  const keys: StepKey[] = ['init', ...(extended ? (['stub_author'] as const) : []), 'execute', 'qc', 'triage']
  if (run.pipeline_version === 'v2') keys.push('testing')

  // An unrecognised phase marks no step: the caller adds an indeterminate marker after the last one.
  if (!isKnownPhase(run.phase)) return keys.map((key) => step(key, 'future', false))
  if (!extended && run.pipeline_version !== 'v2') return legacySteps(run, keys)

  const finished = runStatusGroup(run) === 'completed'
  const notRecorded = isTerminal(run.status) && run.testing === null && run.test_status === null
  const position = finished ? keys.length : (phasePosition(run, keys) ?? 0)
  const doneTone: Tone = run.status === 'completed_with_findings' ? 'warning' : 'success'
  return keys.map((key, index) => {
    const done = index < position
    if (key === 'testing' && (finished || notRecorded)) return testingStep(run)
    if (key === 'stub_author') {
      const special = stubAuthorStep(run, done, done)
      if (special) return special
    }
    if (done) return step(key, doneTone, true)
    if (index === position) {
      if (key === 'testing' && isPaused(run)) return step(key, 'waiting', false, 'Paused')
      return currentStep(key, run.status)
    }
    return step(key, 'future', false)
  })
}

export interface PhaseTimelineProps {
  runId: string
}

export function PhaseTimeline({ runId }: PhaseTimelineProps) {
  const run = useFactoryStore((state) => state.runs[runId])
  if (!run || !run.phase) return null

  const steps = buildTimeline(run)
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
                  className={cx(`cfab-phase-timeline__icon--${entry.tone}`, entry.spin && 'cfab-spin')}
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
