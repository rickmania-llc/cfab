// How the state of a factory run becomes steps, for the run page and for the bots. The words and icons are theirs.

import { isLegacyRun, isPaused, isTerminal, runStatusGroup } from './runStatus'
import type { RunStateSnapshot } from './types/factory'

export type StepKey = 'init' | 'stub_author' | 'execute' | 'qc' | 'triage' | 'testing'
export type StepTone = 'success' | 'warning' | 'error' | 'active' | 'future' | 'skipped' | 'waiting' | 'neutral'
/** The icon of its tone, but for two ways a run can stop. */
export type StepIcon = StepTone | 'ban' | 'circle'

export interface RunStep {
  key: StepKey
  tone: StepTone
  icon: StepIcon
  note?: string
  /** Whether the connector after this step is filled. */
  passed: boolean
}

const VERDICT_TONES: Record<string, StepTone> = {
  pass: 'success',
  fixed: 'success',
  failing: 'error',
  not_run: 'warning',
  'n/a': 'neutral'
}

function humanise(reason: string | null | undefined): string | undefined {
  return reason ? reason.replace(/_/g, ' ') : undefined
}

function stubAuthorPending(run: RunStateSnapshot): boolean {
  return run.test_contract === null || run.test_contract.status === null
}

/** The index of the step the phase points at; `steps.length` once everything is done; `null` for an unknown phase. */
function phasePosition(run: RunStateSnapshot, steps: readonly StepKey[]): number | null {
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

function step(key: StepKey, tone: StepTone, passed: boolean, note?: string, icon: StepIcon = tone): RunStep {
  return { key, tone, icon, note, passed }
}

// A failed or cancelled run stops on its current step; an unknown status is never shown as either.
function currentStep(key: StepKey, status: string): RunStep {
  if (status === 'failed') return step(key, 'error', false)
  if (status === 'cancelled') return step(key, 'warning', false, undefined, 'ban')
  if (status === 'unknown') return step(key, 'neutral', false, undefined, 'circle')
  return step(key, 'active', false)
}

function stubAuthorStep(run: RunStateSnapshot, done: boolean, passed: boolean): RunStep | null {
  const contract = run.test_contract
  if (contract?.status === 'not_applicable') return step('stub_author', 'skipped', passed, humanise(contract.reason))
  if (!done) return null
  if (contract?.status === 'unavailable') return step('stub_author', 'warning', passed, humanise(contract.reason))
  return null
}

function testingStep(run: RunStateSnapshot): RunStep {
  if (run.testing === null && (run.test_status === 'n/a' || run.test_status === 'not_run')) {
    return step('testing', 'skipped', false, run.test_status_reason ?? undefined)
  }
  if (run.testing === null && run.test_status === null) return step('testing', 'neutral', false, 'Not recorded')
  const tone: StepTone =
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

export function isKnownPhase(phase: string): boolean {
  return KNOWN_PHASES.has(phase)
}

function legacySteps(run: RunStateSnapshot, keys: readonly StepKey[]): RunStep[] {
  const position = phasePosition(run, keys) ?? 0
  const doneStepTone: StepTone = run.status === 'completed_with_findings' ? 'warning' : 'success'
  return keys.map((key, index) => {
    if (index < position) return step(key, doneStepTone, true)
    if (index === position) return currentStep(key, run.status)
    return step(key, 'future', false)
  })
}

/** The steps of a run in their order, with how each stands. */
export function runSteps(run: RunStateSnapshot): RunStep[] {
  const extended = !isLegacyRun(run)
  const keys: StepKey[] = ['init', ...(extended ? (['stub_author'] as const) : []), 'execute', 'qc', 'triage']
  if (run.pipeline_version === 'v2') keys.push('testing')

  // An unrecognised phase marks no step: the caller adds an indeterminate marker after the last one.
  if (!isKnownPhase(run.phase)) return keys.map((key) => step(key, 'future', false))
  if (!extended && run.pipeline_version !== 'v2') return legacySteps(run, keys)

  const finished = runStatusGroup(run) === 'completed'
  const notRecorded = isTerminal(run.status) && run.testing === null && run.test_status === null
  const position = finished ? keys.length : (phasePosition(run, keys) ?? 0)
  const doneStepTone: StepTone = run.status === 'completed_with_findings' ? 'warning' : 'success'
  return keys.map((key, index) => {
    const done = index < position
    if (key === 'testing' && (finished || notRecorded)) return testingStep(run)
    if (key === 'stub_author') {
      const special = stubAuthorStep(run, done, done)
      if (special) return special
    }
    if (done) return step(key, doneStepTone, true)
    if (index === position) {
      if (key === 'testing' && isPaused(run)) return step(key, 'waiting', false, 'Paused')
      return currentStep(key, run.status)
    }
    return step(key, 'future', false)
  })
}

export type BarColour = 'green' | 'blue' | 'orange' | 'red' | 'grey'

const BAR_COLOURS: Partial<Record<string, BarColour>> = {
  success: 'green',
  // Only a step that is passed can have a warning while its run goes on.
  warning: 'green',
  active: 'blue',
  waiting: 'orange',
  error: 'red'
}

export function barColour(tone: string): BarColour {
  return BAR_COLOURS[tone] ?? 'grey'
}
