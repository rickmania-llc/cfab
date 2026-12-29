import type { Dirent } from 'node:fs'
import { readdir } from 'node:fs/promises'
import { join } from 'node:path'
import type {
  FactoryRunListResponse,
  FactoryRunSummary,
  FactoryRequirement,
  PhaseTimings,
  RequirementStatus,
  RunArtifactEntry,
  RunSession,
  RunsFilter,
  RunStateSnapshot,
  TestContractState,
  TestingPause,
  TestingPauseRecord,
  TestingProgress,
  TestTrack
} from '@shared/types/factory'
import { normalizeRunStatus } from '../../../shared/runStatus'
import { asArray, asNumber, asObject, asString, asStringArray } from '../../../shared/guards'
import { fileExists, readJsonFile, readMarkdownFile } from '../storeIo'
import {
  factoryRunsDir,
  runDiffHtmlPath,
  runDir,
  runE2ePath,
  runQcReportPath,
  runStateJsonPath,
  runTriageReportPath
} from '../pathResolver'
import { parseProgressMd } from './progressMdParser'
import { getFeature } from './planning'
import { isSafeSegment } from '../safeSegment'
import type { RunRecord } from '@shared/types/planning'

interface RawRequirement {
  id?: number
  title?: string
  status?: string
}

interface RawRunState {
  run_id: string
  status?: unknown
  phase?: string
  project_name?: string
  project_root?: string
  worktree_path?: string
  plan_path?: string
  base_branch?: string
  dev_branch?: string
  started_at?: string
  completed_at?: unknown
  total_cost_usd?: number
  requirements_completed?: number
  requirements_total?: number
  qc_status?: string | null
  triage_status?: string | null
  phase_timings?: PhaseTimings
  source?: string
  last_heartbeat_at?: string
  /** Per-requirement completions mirrored from progress.md; absent on older runs, where `getRun` parses progress.md itself. */
  requirements?: RawRequirement[]
  pipeline_version?: unknown
  deploy_commit?: unknown
  epic_slug?: unknown
  feature_slug?: unknown
  rd_slug?: unknown
  test_status?: unknown
  test_status_reason?: unknown
  test_track?: unknown
  testing?: unknown
  testing_pause?: unknown
  test_contract?: unknown
  artifacts?: unknown
  models?: unknown
  session?: unknown
}

const KNOWN_REQUIREMENT_STATUSES: readonly RequirementStatus[] = ['pending', 'in_progress', 'complete', 'failed']

function normalizeRequirementStatus(status: string | undefined): RequirementStatus {
  return (KNOWN_REQUIREMENT_STATUSES as readonly string[]).includes(status ?? '')
    ? (status as RequirementStatus)
    : 'pending'
}

/** Drops any entry without a numeric `id`, so a malformed or future-shaped entry never crashes the read. */
function mapRawRequirements(raw: RawRequirement[] | undefined): FactoryRequirement[] {
  if (!raw) return []
  return raw
    .filter((entry): entry is RawRequirement & { id: number } => typeof entry.id === 'number')
    .map((entry) => ({
      id: entry.id,
      title: entry.title ?? '',
      status: normalizeRequirementStatus(entry.status)
    }))
}

/** Whether this pass has saved something for the case. The results of a pass are written only when it is over. */
async function hasEvidence(cfabDir: string, runId: string, id: string, pass: number): Promise<boolean> {
  if (!isSafeSegment(id)) return false
  const names = await readdir(join(runDir(cfabDir, runId), 'evidence', id)).catch(() => [])
  return names.some((name) => name.startsWith(`p${pass}-`))
}

/** Null outside a pass over every case: how many a fix round tests is nowhere. The cases a person or nobody runs do not count. */
async function readTestCases(cfabDir: string, runId: string, testing: unknown): Promise<RunStateSnapshot['test_cases']> {
  const { stage, e2e_lock } = asObject(testing) ?? {}
  const locked = asObject(asObject(e2e_lock)?.cases)
  if (!locked || (stage !== 'initial' && stage !== 'final')) return null
  const ids = Object.entries(locked).filter(([, entry]) => !asObject(entry)?.human_only && !asObject(entry)?.obsolete).map(([id]) => id)
  if (ids.length === 0) return null
  const results = await readJsonFile<{ passes?: unknown }>(join(runDir(cfabDir, runId), 'e2e-results.json'))
  const passes = asArray(results?.passes).map(asObject)
  if (passes.some((pass) => pass?.stage === stage)) return null
  const seen = await Promise.all(ids.map((id) => hasEvidence(cfabDir, runId, id, passes.length + 1)))
  const done = seen.filter(Boolean).length
  return { at: Math.min(done + 1, ids.length), total: ids.length }
}

function mapTestTrack(raw: unknown): TestTrack | null {
  const track = asObject(raw)
  if (!track) return null
  const id = asString(track.id)
  if (id === null) return null
  const values: Record<string, string> = {}
  for (const [name, value] of Object.entries(asObject(track.values) ?? {})) {
    if (typeof value === 'string') values[name] = value
  }
  return { id, label: asString(track.label) ?? id, values }
}

function mapTestingPause(raw: unknown): TestingPause | null {
  const pause = asObject(raw)
  if (!pause) return null
  return {
    step: asString(pause.step),
    stage: asString(pause.stage),
    reason: asString(pause.reason),
    error: asString(pause.error),
    tried: asString(pause.tried),
    check: asString(pause.check),
    paused_at: asString(pause.paused_at)
  }
}

function mapTestingPauseRecord(raw: unknown): TestingPauseRecord | null {
  const pause = mapTestingPause(raw)
  const record = asObject(raw)
  if (!pause || !record) return null
  return { ...pause, cleared_at: asString(record.cleared_at), action: asString(record.action) }
}

function mapTesting(raw: unknown): TestingProgress | null {
  const testing = asObject(raw)
  if (!testing) return null
  const pauses = Array.isArray(testing.pauses) ? testing.pauses : []
  return {
    status: asString(testing.status),
    stage: asString(testing.stage),
    step: asString(testing.step),
    rounds_used: asNumber(testing.rounds_used),
    placed_files: asStringArray(testing.placed_files),
    pauses: pauses.map(mapTestingPauseRecord).filter((p): p is TestingPauseRecord => p !== null),
    started_at: asString(testing.started_at),
    ended_at: asString(testing.ended_at)
  }
}

function mapSession(raw: unknown): RunSession | null {
  const session = asObject(raw)
  if (!session) return null
  return { id: asString(session.id), agent: asString(session.agent), conversation_id: asString(session.conversation_id) }
}

function mapTestContract(raw: unknown): TestContractState | null {
  const contract = asObject(raw)
  if (!contract) return null
  return { status: asString(contract.status), reason: asString(contract.reason) }
}

function mapArtifacts(raw: unknown): Record<string, RunArtifactEntry> | null {
  const artifacts = asObject(raw)
  if (!artifacts) return null
  const mapped: Record<string, RunArtifactEntry> = {}
  for (const [name, value] of Object.entries(artifacts)) {
    const entry = asObject(value)
    if (!entry) continue
    mapped[name] = { path: asString(entry.path) ?? name, kind: asString(entry.kind) ?? 'other' }
  }
  return mapped
}

function computeElapsedMs(startedAt: string | undefined, completedAt: string | undefined | null): number {
  if (!startedAt) return 0
  const start = Date.parse(startedAt)
  if (Number.isNaN(start)) return 0
  const end = completedAt ? Date.parse(completedAt) : Date.now()
  if (Number.isNaN(end)) return 0
  return Math.max(0, end - start)
}

// A paused run's clock stops at the pause: the waiting session does no work until the user replies.
function elapsedEnd(state: RawRunState, status: string, pause: TestingPause | null): string | null {
  if (status === 'running' && pause?.paused_at) return pause.paused_at
  return asString(state.completed_at)
}

async function readRunState(cfabDir: string, runId: string): Promise<RawRunState | undefined> {
  return readJsonFile<RawRunState>(runStateJsonPath(cfabDir, runId))
}

export async function getRuns(cfabDir: string, filter?: RunsFilter): Promise<FactoryRunListResponse> {
  const runsDir = factoryRunsDir(cfabDir)

  let entries: Dirent[] = []
  try {
    entries = await readdir(runsDir, { withFileTypes: true })
  } catch {
    return { runs: [] }
  }

  const runs: FactoryRunSummary[] = []
  for (const entry of entries) {
    if (!entry.isDirectory()) continue
    const runId = entry.name
    // A run dir with no run-state.json is skipped, not an error (matches
    // the `list runs` CLI view's own convention).
    const state = await readRunState(cfabDir, runId)
    if (!state) continue

    const { status, raw: rawStatus } = normalizeRunStatus(state.status)
    const track = mapTestTrack(state.test_track)
    const pause = mapTestingPause(state.testing_pause)
    const deployCommit = asString(state.deploy_commit)
    const summary: FactoryRunSummary = {
      run_id: state.run_id ?? runId,
      project_name: state.project_name ?? 'unknown',
      status,
      raw_status: rawStatus,
      phase: state.phase ?? '',
      requirements_completed: state.requirements_completed ?? 0,
      requirements_total: state.requirements_total ?? 0,
      started_at: state.started_at ?? '',
      elapsed_ms: computeElapsedMs(state.started_at, elapsedEnd(state, status, pause)),
      dev_branch: state.dev_branch,
      ...(state.project_root ? { project_root: state.project_root } : {}),
      ...(state.base_branch ? { base_branch: state.base_branch } : {}),
      ...(deployCommit ? { deploy_commit: deployCommit } : {}),
      source: state.source,
      last_heartbeat_at: state.last_heartbeat_at,
      completed_at: asString(state.completed_at) ?? undefined,
      pipeline_version: asString(state.pipeline_version),
      epic_slug: asString(state.epic_slug),
      feature_slug: asString(state.feature_slug),
      rd_slug: asString(state.rd_slug),
      ...(state.plan_path ? { plan_path: state.plan_path } : {}),
      test_status: asString(state.test_status),
      test_track: track ? { id: track.id, label: track.label } : null,
      testing_pause: pause ? { reason: pause.reason, step: pause.step, paused_at: pause.paused_at } : null,
      session: mapSession(state.session)
    }

    if (!filter?.status || summary.status === filter.status) {
      runs.push(summary)
    }
  }

  return { runs }
}

/** The run's `factory_runs[]` entry, looked up in the feature its run-state names (slugs, else plan path). */
export async function getRunRecord(cfabDir: string, runId: string): Promise<RunRecord | null> {
  const state = await readRunState(cfabDir, runId)
  if (!state) return null
  let epic = asString(state.epic_slug)
  let feature = asString(state.feature_slug)
  if (!epic || !feature) {
    const match = /(?:^|\/)planning\/epics\/([^/]+)\/features\/([^/]+)\/plans\//.exec(
      (state.plan_path ?? '').replace(/\\/g, '/')
    )
    if (!match) return null
    ;[, epic, feature] = match
  }
  if (!isSafeSegment(epic) || !isSafeSegment(feature)) return null
  const detail = await getFeature(cfabDir, epic, feature)
  const entry = detail?.factory_runs.find((candidate) => candidate.run_id === runId)
  return entry ? { epic, feature, entry } : null
}

/** The truthful first read of one run; the live log and connection state are layered on by the renderer's store. */
export async function getRun(cfabDir: string, runId: string): Promise<RunStateSnapshot | null> {
  const state = await readRunState(cfabDir, runId)
  if (!state) return null

  const artifacts = mapArtifacts(state.artifacts)
  const [hasDiff, hasQcReport, hasTriageReport, hasE2e] = artifacts
    ? ['DIFF.md', 'qc-report.md', 'triage-report.md', 'e2e.md'].map((name) => name in artifacts)
    : await Promise.all([
        fileExists(runDiffHtmlPath(cfabDir, runId)),
        fileExists(runQcReportPath(cfabDir, runId)),
        fileExists(runTriageReportPath(cfabDir, runId)),
        fileExists(runE2ePath(cfabDir, runId))
      ])

  // Older run-states carry no requirements[]; their progress.md has the same checkpoints.
  let requirements = mapRawRequirements(state.requirements)
  if (requirements.length === 0) {
    const progressMdText = await readMarkdownFile(join(runDir(cfabDir, runId), 'progress.md'))
    requirements = parseProgressMd(progressMdText)
  }
  // CLI bookkeeping never fills the scalar counts, so a real breakdown wins whenever one exists.
  const requirementsCompleted =
    requirements.length > 0
      ? requirements.filter((entry) => entry.status === 'complete').length
      : (state.requirements_completed ?? 0)
  const requirementsTotal = requirements.length > 0 ? requirements.length : (state.requirements_total ?? 0)

  const { status, raw: rawStatus } = normalizeRunStatus(state.status)
  const pause = mapTestingPause(state.testing_pause)
  const testCases = await readTestCases(cfabDir, runId, state.testing)
  return {
    run_id: state.run_id ?? runId,
    project_name: state.project_name ?? 'unknown',
    status,
    raw_status: rawStatus,
    phase: state.phase ?? '',
    requirements,
    requirements_completed: requirementsCompleted,
    requirements_total: requirementsTotal,
    current_requirement_id: null,
    current_session_id: null,
    total_cost_usd: state.total_cost_usd ?? 0,
    started_at: state.started_at ?? '',
    elapsed_ms: computeElapsedMs(state.started_at, elapsedEnd(state, status, pause)),
    worktree_path: state.worktree_path ?? '',
    project_root: state.project_root,
    plan_path: state.plan_path,
    base_branch: state.base_branch,
    dev_branch: state.dev_branch,
    has_diff: hasDiff,
    has_qc_report: hasQcReport,
    has_triage_report: hasTriageReport,
    has_e2e: hasE2e,
    buffer_available: false,
    buffer_start_seq: 0,
    qc_status: state.qc_status ?? null,
    triage_status: state.triage_status ?? null,
    phase_timings: state.phase_timings,
    source: state.source,
    completed_at: asString(state.completed_at) ?? undefined,
    pipeline_version: asString(state.pipeline_version),
    deploy_commit: asString(state.deploy_commit),
    epic_slug: asString(state.epic_slug),
    feature_slug: asString(state.feature_slug),
    rd_slug: asString(state.rd_slug),
    test_status: asString(state.test_status),
    test_status_reason: asString(state.test_status_reason),
    test_track: mapTestTrack(state.test_track),
    testing: mapTesting(state.testing),
    testing_pause: pause,
    test_cases: testCases,
    test_contract: mapTestContract(state.test_contract),
    artifacts,
    models: asObject(state.models),
    session: mapSession(state.session)
  }
}
