// The one run-status classification every main and renderer module uses.

export type RunStatus =
  | 'pending'
  | 'running'
  | 'completed'
  | 'completed_with_findings'
  | 'failed'
  | 'cancelled'
  | 'unknown'

const KNOWN_RUN_STATUSES: ReadonlySet<string> = new Set<RunStatus>([
  'pending',
  'running',
  'completed',
  'completed_with_findings',
  'failed',
  'cancelled'
])

export const TERMINAL_RUN_STATUSES: ReadonlySet<RunStatus> = new Set<RunStatus>([
  'completed',
  'completed_with_findings',
  'failed',
  'cancelled'
])

const RESUMABLE_PIPELINE_VERSIONS: ReadonlySet<string> = new Set(['v2'])

// Anything outside the known six is unknown, and a wrong-typed value keeps its text rather than reading as missing.
export function normalizeRunStatus(raw: unknown): { status: RunStatus; raw: string | null } {
  if (raw === undefined || raw === null) return { status: 'unknown', raw: null }
  if (typeof raw !== 'string') return { status: 'unknown', raw: JSON.stringify(raw) ?? String(raw) }
  return { status: KNOWN_RUN_STATUSES.has(raw) ? (raw as RunStatus) : 'unknown', raw }
}

export function isTerminal(status: string): boolean {
  return TERMINAL_RUN_STATUSES.has(status as RunStatus)
}

export interface RunReply {
  /** What is typed at the waiting bot. */
  text: string
  label: string
  /** It cannot be taken back, so it is asked once more. */
  asksFirst: boolean
}

/** Everything that a paused run can be answered with, in the order in which it is offered. */
export const REPLIES: readonly RunReply[] = [
  { text: 'resume', label: 'Resume', asksFirst: false },
  { text: 'skip testing', label: 'Skip testing', asksFirst: false },
  { text: 'cancel', label: 'Cancel the run', asksFirst: true }
]

// A paused run keeps status running; only the open pause record identifies it.
export function isPaused(run: { status: string; testing_pause?: unknown }): boolean {
  return run.status === 'running' && typeof run.testing_pause === 'object' && run.testing_pause !== null
}

export function isActive(run: { status: string; testing_pause?: unknown }): boolean {
  return (run.status === 'pending' || run.status === 'running') && !isPaused(run)
}

/** How an unknown status reads: the raw value, or "missing" when the field is absent. */
export function unknownStatusLabel(raw: string | null | undefined): string {
  return `Unknown (${raw ?? 'missing'})`
}

/** The paused run's one-line state, as the row and the header show it. */
export function pausedLabel(reason: string | null | undefined): string {
  return reason ? `Paused — waiting for you: ${reason}` : 'Paused — waiting for you'
}

export type RunStatusGroup = 'waiting' | 'active' | 'completed' | 'failed' | 'unknown'

/** The navigator group a run belongs to; a paused run waits for the user rather than counting as active. */
export function runStatusGroup(run: { status: string; testing_pause?: unknown }): RunStatusGroup {
  if (isPaused(run)) return 'waiting'
  if (isActive(run)) return 'active'
  if (run.status === 'completed' || run.status === 'completed_with_findings') return 'completed'
  if (isTerminal(run.status)) return 'failed'
  return 'unknown'
}

// A run from before the stub author and testing phases renders as it did then: four timeline steps, no timing totals.
export function isLegacyRun(run: {
  test_contract: unknown
  phase_timings?: Readonly<Record<string, unknown>>
  pipeline_version: string | null
}): boolean {
  return run.test_contract === null && !run.phase_timings?.stub_author && run.pipeline_version !== 'v2'
}

export function isCancellable(run: { status: string }): boolean {
  return run.status === 'running'
}

// The factory skill's resume refuses terminal runs, so only a running run of a known pipeline qualifies.
export function isResumable(run: { status: string; pipeline_version?: string | null }): boolean {
  if (run.status !== 'running') return false
  const version = run.pipeline_version
  return version === undefined || version === null || RESUMABLE_PIPELINE_VERSIONS.has(version)
}
