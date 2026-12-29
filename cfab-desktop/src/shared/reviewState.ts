// A recorded run's review state, and which runs hold a feature back from executed. Display only: the CLI's
// answer decides every mark-executed click.
import type { FactoryRunRef, Feature, SignOff } from './types/planning'

const GATING_TEST_STATUSES: ReadonlySet<string> = new Set(['failing', 'not_run'])

export type ReviewState =
  | { kind: 'signed-off'; outcome: string; signedAt: string | null }
  | { kind: 'awaiting-review' }
  | { kind: 'not-reviewed' }
  | { kind: 'not-recorded' }

export interface ExecutedHold {
  run_id: string
  plan_slug: string
  test_status: string | null
  sign_off_outcome: string | null
}

type SignOffFields = Pick<FactoryRunRef, 'sign_off' | 'sign_off_history'>

const OUTCOME_LABELS: Readonly<Record<string, string>> = {
  approved: 'Approved',
  'changes-requested': 'Changes requested',
  blocked: 'Blocked'
}

export function reviewStateLabel(state: ReviewState): string {
  switch (state.kind) {
    case 'signed-off':
      return Object.hasOwn(OUTCOME_LABELS, state.outcome)
        ? OUTCOME_LABELS[state.outcome]
        : `Review: ${state.outcome || 'unknown'}`
    case 'awaiting-review':
      return 'Awaiting review'
    case 'not-reviewed':
      return 'Not reviewed'
    default:
      return 'Not recorded'
  }
}

export function latestSignOff(entry: SignOffFields): SignOff | null {
  if (entry.sign_off) return entry.sign_off
  const history = entry.sign_off_history
  return history && history.length > 0 ? (history[history.length - 1] ?? null) : null
}

export function reviewStateOf(entry: FactoryRunRef | null): ReviewState {
  if (!entry) return { kind: 'not-recorded' }
  const signOff = latestSignOff(entry)
  if (signOff) return { kind: 'signed-off', outcome: signOff.outcome, signedAt: signOff.signed_at }
  if (entry.test_status && GATING_TEST_STATUSES.has(entry.test_status)) return { kind: 'awaiting-review' }
  return { kind: 'not-reviewed' }
}

/** Entries recorded before the review model carry none of these, and show no review state at all. */
export function hasReviewFields(entry: FactoryRunRef): boolean {
  return (
    entry.pipeline_version !== undefined ||
    entry.test_status !== undefined ||
    entry.sign_off !== undefined ||
    entry.sign_off_history !== undefined
  )
}

function runAllowsExecuted(entry: FactoryRunRef): boolean {
  if (!entry.test_status || !GATING_TEST_STATUSES.has(entry.test_status)) return true
  return latestSignOff(entry)?.outcome === 'approved'
}

// The plan's run with the greatest completed_at, compared as strings: a missing one sorts first and a tie
// goes to the later entry, exactly as the CLI's predicate does.
export function latestRunForPlan(runs: readonly FactoryRunRef[], planSlug: string): FactoryRunRef | null {
  let latest: FactoryRunRef | null = null
  let latestKey = ''
  for (const entry of runs) {
    if (entry.plan_slug !== planSlug) continue
    const key = entry.completed_at || ''
    if (latest === null || key >= latestKey) {
      latest = entry
      latestKey = key
    }
  }
  return latest
}

/** Each plan's latest run that does not allow executed, in plan order. */
export function executedHolds(feature: Pick<Feature, 'plans' | 'factory_runs'>): ExecutedHold[] {
  const holds: ExecutedHold[] = []
  for (const plan of feature.plans) {
    const entry = latestRunForPlan(feature.factory_runs, plan.slug)
    if (entry !== null && !runAllowsExecuted(entry)) {
      holds.push({
        run_id: entry.run_id,
        plan_slug: entry.plan_slug,
        test_status: entry.test_status ?? null,
        sign_off_outcome: latestSignOff(entry)?.outcome ?? null
      })
    }
  }
  return holds
}
