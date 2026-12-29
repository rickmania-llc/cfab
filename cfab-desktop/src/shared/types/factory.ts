// Factory-domain types for the run loader's read-only slice (`getRuns`/`getRun`) and the
// renderer's run state built over it.

import type { RunStatus } from '../runStatus'

export type { RunStatus }

export type RequirementStatus = 'pending' | 'in_progress' | 'complete' | 'failed'

export type PhaseStatus = 'initialized' | 'executing' | 'complete'

export interface FactoryRunSummary {
  run_id: string
  project_name: string
  status: RunStatus
  /** The status string as written, `null` when the field is missing; shown for an `unknown` status. */
  raw_status: string | null
  phase: string
  requirements_completed: number
  requirements_total: number
  started_at: string
  elapsed_ms: number
  dev_branch?: string
  /** The repository the run worked in, as recorded at bootstrap; matches a run to a project's git branches. */
  project_root?: string
  /** The branch the dev branch was cut from; the default base when comparing it. */
  base_branch?: string
  /** The commit deployed for testing, when the run reached testing; measures how far the branch has moved since. */
  deploy_commit?: string
  /** `"cli"` for a run launched with `/cfab-factory` from a terminal; drives the CLI badge and the Cancel guard. */
  source?: string
  last_heartbeat_at?: string
  completed_at: string | undefined
  pipeline_version: string | null
  epic_slug: string | null
  feature_slug: string | null
  rd_slug: string | null
  plan_path?: string
  test_status: string | null
  test_track: TestTrackRef | null
  testing_pause: TestingPauseSummary | null
  session: RunSession | null
}

/** The agent session a run says it goes on in; each part is null where the run does not know it. */
export interface RunSession {
  id: string | null
  agent: string | null
  conversation_id: string | null
}

export interface TestTrackRef {
  id: string
  label: string
}

export interface TestTrack extends TestTrackRef {
  values: Record<string, string>
}

/** The open environment pause of a testing-phase run; every field is a string as bookkeeping writes it. */
export interface TestingPause {
  step: string | null
  stage: string | null
  reason: string | null
  error: string | null
  tried: string | null
  check: string | null
  paused_at: string | null
}

export type TestingPauseSummary = Pick<TestingPause, 'reason' | 'step' | 'paused_at'>

export interface TestingPauseRecord extends TestingPause {
  cleared_at: string | null
  action: string | null
}

export interface TestingProgress {
  status: string | null
  stage: string | null
  step: string | null
  rounds_used: number | null
  placed_files: string[]
  pauses: TestingPauseRecord[]
  started_at: string | null
  ended_at: string | null
}

export interface TestContractState {
  status: string | null
  reason: string | null
}

export interface RunArtifactEntry {
  path: string
  kind: string
}

export interface FactoryRunListResponse {
  runs: FactoryRunSummary[]
}

export interface RunsFilter {
  status?: RunStatus
}

export interface FactoryRequirement {
  id: number
  title: string
  status: RequirementStatus
}

export interface FactoryRun {
  run_id: string
  project_name: string
  status: RunStatus
  phase: string
  requirements_completed: number
  requirements_total: number
  started_at: string
  elapsed_ms: number
  requirements: FactoryRequirement[]
  current_requirement_id: number | null
  current_session_id: string | null
  total_cost_usd: number
  worktree_path: string
  has_diff?: boolean
  has_qc_report?: boolean
  has_triage_report?: boolean
  has_e2e?: boolean
  source?: string
  last_heartbeat_at?: string
}

export interface PhaseTiming {
  started_at: string
  elapsed_ms: number
  cost_usd: number
}

export type PhaseTimings = Record<string, PhaseTiming>

export interface LogEntry {
  type: string
  timestamp: string
  content: string
  tool_name?: string
  tool_input?: string
  requirement_id?: number
  phase?: string
}

/** `getRun`'s first read of a run; the renderer's store layers the live log and connection state on top. */
export interface RunStateSnapshot {
  run_id: string
  project_name: string
  status: RunStatus
  raw_status: string | null
  phase: string
  requirements: FactoryRequirement[]
  requirements_completed: number
  requirements_total: number
  current_requirement_id: number | null
  current_session_id: string | null
  total_cost_usd: number
  started_at: string
  elapsed_ms: number
  worktree_path: string
  project_root?: string
  plan_path?: string
  base_branch?: string
  dev_branch?: string
  has_diff?: boolean
  has_qc_report?: boolean
  has_triage_report?: boolean
  has_e2e?: boolean
  buffer_available: boolean
  buffer_start_seq: number
  qc_status?: string | null
  triage_status?: string | null
  phase_timings?: PhaseTimings
  /** `"cli"` for a terminal-launched run; backs the header's CLI badge and Cancel guard. */
  source?: string
  completed_at: string | undefined
  pipeline_version: string | null
  deploy_commit: string | null
  epic_slug: string | null
  feature_slug: string | null
  rd_slug: string | null
  test_status: string | null
  test_status_reason: string | null
  test_track: TestTrack | null
  testing: TestingProgress | null
  testing_pause: TestingPause | null
  /** The test case it is at, counted by those with a result; null before the cases are fixed. */
  test_cases: { at: number; total: number } | null
  test_contract: TestContractState | null
  /** The run dir's own file listing with kinds, `null` for runs from before the map existed. */
  artifacts: Record<string, RunArtifactEntry> | null
  /** Carried through for completeness; nothing displays it. */
  models: Record<string, unknown> | null
  session: RunSession | null
}

/** The run monitor's state: the snapshot plus the live log, connection flag and sequence the renderer's store keeps. */
export interface RunState extends RunStateSnapshot {
  log: LogEntry[]
  ws_connected: boolean
  last_seq: number
  /** A failed re-read or an unsurfaced failure, set by the store; cleared by a later clean terminal state or cleanup. */
  error?: { message: string; phase?: string }
}
