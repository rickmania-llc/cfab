// The app's `cfab` calls for the renderer and main: writes run one at a time, reads run beside them, and a failed
// command comes back as a typed result instead of a throw.

import { randomUUID } from 'node:crypto'
import { sessionEndAnswers, type SessionEndAnswer } from './sessionAnswers'
import { spawnCfab } from './spawn'
import { toCliResult, toQueryResult, toValidateResult, toDataResult, toRoadmapDataResult, diffValidateIssues, type DataResult } from './envelope'
import { MutationQueue } from './queue'
import { withChosenFile } from './backlogVerbs'
import {
  buildMutateArgv,
  buildMutateEnv,
  buildMutateStdin,
  fetchBranches,
  probeCapabilities,
  DATA_RESULT_VERBS,
  LONG_RUNNING_VERBS
} from './verbMap'
import type {
  BranchCreateArgs,
  BranchInfo,
  CliMutateArgsMap,
  CliMutateVerb,
  CliQueryOpts,
  CliResult,
  ConfigShowResult,
  QueryResult,
  ValidateResult,
  VerbCapabilityMap
} from '../../shared/types/cli'
import type { CliProgressPayload, WorkRef } from '../../shared/ipc'
import { SESSIONS_ENDED_AT_ONCE, SESSIONS_END_MARGIN_MS, SESSIONS_END_WAIT_MS, SESSIONS_TIMEOUT_MS } from '../../shared/sessionLimits'
import type { ContextOverviewData, ContextStatusData } from './contextTypes'
import type { CliProjectListEntry } from './projectTypes'
import { isEpicArg, isFeatureArg, isRoadmapSlug } from '../../shared/roadmap/roadmapIds'

/** Bound for a quick call (a write, a keyword search, a read view), which normally takes well under a second. */
const WARM_OP_TIMEOUT_MS = 10_000

/** Bounds a hung long-running verb (a branch switch or fork, an export or an import) so it cannot wedge the queue. */
const LONG_OP_TIMEOUT_MS = 600_000

/** A read of a large backlog, or of every past run, on a slow disk. */
const BACKLOG_READ_TIMEOUT_MS = 30_000

/** Semantic and hybrid search load the embedding model on every call, which takes seconds, so they get longer. */
const DEEP_SEARCH_TIMEOUT_MS = 15_000

/** `setup --check` reads every deployed file; a slow disk must not be mistaken for a hang. */
export const SETUP_CHECK_TIMEOUT_MS = 30_000
export const SETUP_RUN_TIMEOUT_MS = LONG_OP_TIMEOUT_MS
export const SETUP_PROGRESS_MESSAGE = 'Setting up CFAB for this account'

export interface CliInvokerDeps {
  /** Read on every call, so a changed store directory setting applies without a restart. */
  getCfabDir: () => Promise<string>
  /** Start and end of long commands, for the status bar's spinner. */
  onProgress?: (payload: CliProgressPayload) => void
  /** Runs after a successful `branch switch`: the switch moves the store symlink, which the manifest watch notices only a moment later. */
  onBranchSwitched?: () => Promise<void>
  /** Replaces `spawnCfab`, so the system harness can record calls without starting a process. */
  spawn?: typeof spawnCfab
}

function workOptions(work: WorkRef | null): string[] {
  switch (work?.kind) {
    case 'epic': return ['--epic', work.epic]
    case 'feature': return ['--feature', `${work.epic}/${work.feature}`]
    case 'roadmap': return ['--roadmap', `${work.epic}/${work.roadmap}`]
    case 'project': return ['--project', work.project]
    default: return ['--none']
  }
}

export class CliInvoker {
  private readonly deps: CliInvokerDeps
  private readonly queue = new MutationQueue()
  private capsProbe: { cfabDir: string; promise: Promise<VerbCapabilityMap> } | null = null

  constructor(deps: CliInvokerDeps) {
    this.deps = deps
  }

  private spawn(argv: string[], options: Parameters<typeof spawnCfab>[1]): ReturnType<typeof spawnCfab> {
    return (this.deps.spawn ?? spawnCfab)(argv, options)
  }

  /** `cfab sessions --json`, which settles records and takes over new names. Never queued; it rejects when it failed. */
  async settleSessions(): Promise<void> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['sessions', '--json'], { cfabDir, timeoutMs: SESSIONS_TIMEOUT_MS })
    if (raw.exitCode !== 0) throw new Error(`cfab sessions ended with ${raw.timedOut ? 'a time-out' : raw.exitCode}`)
  }

  /** `cfab sessions end` for held sessions. Never queued: a long export must not hold it up. */
  async endSessions(ids: string[]): Promise<SessionEndAnswer[] | null> {
    const cfabDir = await this.deps.getCfabDir()
    const timeoutMs = Math.ceil(ids.length / SESSIONS_ENDED_AT_ONCE) * SESSIONS_END_WAIT_MS + SESSIONS_END_MARGIN_MS
    return sessionEndAnswers(await this.spawn(['sessions', 'end', ...ids, '--yes', '--json'], { cfabDir, timeoutMs }))
  }

  /** `cfab sessions rename`; null takes the name away. Never queued. It answers with nothing or the reason. */
  async renameSession(id: string, name: string | null): Promise<string | null> {
    const cfabDir = await this.deps.getCfabDir()
    // The name is the user's own text and may look like an option.
    const args = name === null ? ['--none', '--json', id] : ['--json', '--', id, name]
    const raw = await this.spawn(['sessions', 'rename', ...args], { cfabDir, timeoutMs: SESSIONS_TIMEOUT_MS })
    const result = toCliResult(raw, 'sessions rename')
    return result.ok ? null : (result.message ?? 'The command failed without a reason.')
  }

  /** `cfab sessions link`; null takes the work away. Never queued. It answers with nothing or the reason. */
  async linkSession(id: string, work: WorkRef | null): Promise<string | null> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['sessions', 'link', id, ...workOptions(work), '--json'], { cfabDir, timeoutMs: SESSIONS_TIMEOUT_MS })
    const result = toCliResult(raw, 'sessions link')
    return result.ok ? null : (result.message ?? 'The command failed without a reason.').replace(/\s+/g, ' ').trim()
  }

  /** `cfab sessions config --json`, about the store of the app or, as a terminal would, the usual one. Never queued. */
  async sessionsConfig(isUsualStore: boolean): Promise<CliResult> {
    return toCliResult(await this.spawn(['sessions', 'config', '--json'], await this.sessionsOptions(isUsualStore)), 'sessions config')
  }

  /** `cfab sessions on`, `off` and `config`, one at a time with the other writes. */
  async changeSessions(args: string[], isUsualStore: boolean): Promise<CliResult> {
    return this.queue.enqueue(async () =>
      toCliResult(await this.spawn(['sessions', ...args, '--json'], await this.sessionsOptions(isUsualStore)), `sessions ${args[0]}`)
    )
  }

  private async sessionsOptions(isUsualStore: boolean): Promise<NonNullable<Parameters<typeof spawnCfab>[1]>> {
    const store = isUsualStore ? { env: { CFAB_DIR: undefined } } : { cfabDir: await this.deps.getCfabDir() }
    return { ...store, timeoutMs: SESSIONS_TIMEOUT_MS }
  }

  /** Read-only `setup --check`; never queued, so it answers while a write is running. */
  async setupCheck(): Promise<DataResult<unknown>> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['setup', '--check'], { cfabDir, timeoutMs: SETUP_CHECK_TIMEOUT_MS })
    return toDataResult<unknown>(raw, 'setup')
  }

  /** `cfab setup` on the one mutation queue, with the long bound and a progress start and end. */
  async runSetup(): Promise<CliResult> {
    return this.queue.enqueue(async () => {
      const cfabDir = await this.deps.getCfabDir()
      const opId = randomUUID()
      this.deps.onProgress?.({ opId, phase: 'start', message: SETUP_PROGRESS_MESSAGE })
      try {
        const raw = await this.spawn(['setup'], { cfabDir, timeoutMs: SETUP_RUN_TIMEOUT_MS })
        return toCliResult(raw, 'setup')
      } finally {
        this.deps.onProgress?.({ opId, phase: 'end' })
      }
    })
  }

  /** Writes run one at a time, in the order they were asked for. */
  async mutate<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): Promise<CliResult> {
    return this.queue.enqueue(() => this.runMutate(verb, args))
  }

  private async runMutate<V extends CliMutateVerb>(verb: V, given: CliMutateArgsMap[V]): Promise<CliResult> {
    const cfabDir = await this.deps.getCfabDir()
    const read = verb === 'backlogCompare' ? await withChosenFile(given as CliMutateArgsMap['backlogCompare']) : given
    if ('ok' in read) return read
    const args = read as CliMutateArgsMap[V]
    const argv = buildMutateArgv(verb, args)
    const stdin = buildMutateStdin(verb, args)
    const env = buildMutateEnv(verb, args)
    const longRunning = LONG_RUNNING_VERBS.has(verb)

    // cfab builds without their own duplicate check delete the existing branch's directory when asked to create it again.
    if (verb === 'branch create') {
      const { name } = args as BranchCreateArgs
      const existing = await fetchBranches(cfabDir)
      if (existing.some((branch) => branch.name === name)) {
        return { ok: false, verb, code: 'PRECONDITION_ERROR', message: `Branch '${name}' already exists` }
      }
    }

    // Progress is an interim push for long verbs only; store:reloaded, not this, triggers data reloads.
    const opId = longRunning ? randomUUID() : undefined
    if (opId) this.deps.onProgress?.({ opId, phase: 'start', message: `Running ${verb}…` })

    const raw = await this.spawn(argv, {
      cfabDir,
      stdin,
      env,
      timeoutMs: longRunning ? LONG_OP_TIMEOUT_MS : WARM_OP_TIMEOUT_MS
    })
    const result = toCliResult(raw, verb, { acceptData: DATA_RESULT_VERBS.has(verb) })

    if (opId) {
      this.deps.onProgress?.({
        opId,
        phase: result.ok ? 'end' : 'error',
        message: result.ok ? undefined : result.message
      })
    }
    if (verb === 'branch switch' && result.ok) {
      // A failed recheck must not turn a switch that already happened into a reported failure.
      await this.deps.onBranchSwitched?.().catch(() => {})
    }
    return result
  }

  /**
   * Runs beside writes. `mode` applies only with `allowDeepSearch`, else it is `keyword`: the other modes take
   * seconds per call, so a typeahead must not reach them by accident.
   */
  async query(q: string, opts: CliQueryOpts = {}): Promise<QueryResult> {
    const cfabDir = await this.deps.getCfabDir()
    const mode = opts.allowDeepSearch ? (opts.mode ?? 'keyword') : 'keyword'
    // The text goes last, after `--`: otherwise a query like `-foo` is read as an option and is a usage error.
    const argv = ['search', '--mode', mode]
    if (opts.project) argv.push('--project', opts.project)
    if (opts.docType) argv.push('--doc-type', opts.docType)
    if (opts.entityType) argv.push('--entity-type', opts.entityType)
    if (opts.limit !== undefined) argv.push('--limit', String(opts.limit))
    argv.push('--', q)
    const raw = await this.spawn(argv, {
      cfabDir,
      timeoutMs: mode === 'keyword' ? WARM_OP_TIMEOUT_MS : DEEP_SEARCH_TIMEOUT_MS
    })
    return toQueryResult(raw, 'search')
  }

  async listBranches(): Promise<BranchInfo[]> {
    const cfabDir = await this.deps.getCfabDir()
    return fetchBranches(cfabDir)
  }

  /**
   * Which verbs the installed `cfab` has. A probe starts one `--help` process per verb, so it is memoized per store
   * directory and shared by concurrent callers. A failed probe is retried; a reinstalled CLI shows after a restart.
   */
  async capabilities(): Promise<VerbCapabilityMap> {
    const cfabDir = await this.deps.getCfabDir()
    let probe = this.capsProbe
    if (probe === null || probe.cfabDir !== cfabDir) {
      const promise = probeCapabilities(cfabDir)
      probe = { cfabDir, promise }
      this.capsProbe = probe
      promise.catch(() => {
        if (this.capsProbe === probe) this.capsProbe = null
      })
    }
    return probe.promise
  }

  /** Read-only `validate`; never queued. */
  async runValidate(): Promise<ValidateResult> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['validate'], { cfabDir })
    return toValidateResult(raw, 'validate')
  }

  /** Runs a mutation between two `validate` calls. `driftDelta` lists the new issues and never changes `result`. */
  async validateAroundMutation<V extends CliMutateVerb>(
    verb: V,
    args: CliMutateArgsMap[V]
  ): Promise<{ result: CliResult; driftDelta: string[] }> {
    const before = await this.runValidate()
    const result = await this.mutate(verb, args)
    const after = await this.runValidate()
    return { result, driftDelta: diffValidateIssues(before, after) }
  }

  /** Read-only `index progress`: how much of a project is mapped. Never queued. */
  async getIndexProgress(project: string): Promise<DataResult<unknown>> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['index', 'progress', '--', project], { cfabDir, timeoutMs: SESSIONS_TIMEOUT_MS })
    return toDataResult<unknown>(raw, 'index progress')
  }

  /** Read-only `context status`: each project's commits behind. Never queued. */
  async getContextStatus(): Promise<DataResult<ContextStatusData>> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['context', 'status'], { cfabDir })
    return toDataResult<ContextStatusData>(raw, 'context status')
  }

  /** Read-only staleness per system. The CLI has no one verb for this and `context status` together. */
  async getContextOverviewStaleness(): Promise<DataResult<ContextOverviewData>> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['context', 'overview', '--with-staleness'], { cfabDir })
    return toDataResult<ContextOverviewData>(raw, 'context overview')
  }

  /** Read-only `show test-config`: the project's test config with its state, base token and testing summary. Never enqueued. */
  async showTestConfig(projectId: string): Promise<DataResult<unknown>> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['show', 'test-config', projectId], { cfabDir, timeoutMs: WARM_OP_TIMEOUT_MS })
    return toDataResult<unknown>(raw, 'show test-config')
  }

  /** Read-only `list roadmaps`. Never enqueued, so it answers while a write is running. */
  async listRoadmaps(): Promise<DataResult<unknown>> {
    return this.readView('list roadmaps', ['list', 'roadmaps'])
  }

  async showRoadmap(epic: string, slug: string): Promise<DataResult<unknown>> {
    const refused = refuseArgs('show roadmap', [['epic', epic, isEpicArg], ['roadmap', slug, isRoadmapSlug]])
    return refused ?? this.readView('show roadmap', ['show', 'roadmap', epic, slug])
  }

  async showRoadmapLog(epic: string, slug: string): Promise<DataResult<unknown>> {
    const refused = refuseArgs('show roadmap-log', [['epic', epic, isEpicArg], ['roadmap', slug, isRoadmapSlug]])
    return refused ?? this.readView('show roadmap-log', ['show', 'roadmap-log', epic, slug])
  }

  async showFeature(epic: string, feature: string): Promise<DataResult<unknown>> {
    const refused = refuseArgs('show feature', [['epic', epic, isEpicArg], ['feature', feature, isFeatureArg]])
    return refused ?? this.readView('show feature', ['show', 'feature', epic, feature])
  }

  /** One read of `cfab backlog`; the caller has tested the names in *words*. Never queued. */
  async readBacklog(words: string[]): Promise<DataResult<unknown>> {
    return this.readView(`backlog ${words[0]}`, ['backlog', ...words], BACKLOG_READ_TIMEOUT_MS)
  }

  private async readView(verb: string, argv: string[], timeoutMs = WARM_OP_TIMEOUT_MS): Promise<DataResult<unknown>> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(argv, { cfabDir, timeoutMs })
    return toRoadmapDataResult<unknown>(raw, verb)
  }

  /** Read-only `config show` -- the machine-local project roots/overrides (outside the store). Never enqueued. */
  async configShow(): Promise<ConfigShowResult> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['config', 'show'], { cfabDir, timeoutMs: WARM_OP_TIMEOUT_MS })
    return toDataResult(raw, 'config show')
  }

  /** Replaces the ordered project-root list (the Settings save path), serialized like any mutation. */
  async configSetRoots(roots: string[]): Promise<CliResult> {
    return this.mutate('config project-roots set', { roots })
  }

  /** Pins a project to a directory on this machine (the Locate… path). */
  async configSetOverride(projectId: string, path: string): Promise<CliResult> {
    return this.mutate('config override set', { projectId, path })
  }

  /** Read-only `list projects`; the resolved paths are the allowlist for renderer-supplied source roots. */
  async listProjects(): Promise<DataResult<CliProjectListEntry[]>> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['list', 'projects'], { cfabDir })
    return toDataResult<CliProjectListEntry[]>(raw, 'list projects')
  }
}

type ArgRule = [field: string, value: string, rule: (value: unknown) => boolean]

// A value the CLI would refuse, or read as an option, never reaches an argv.
function refuseArgs(verb: string, rules: ArgRule[]): DataResult<unknown> | null {
  const bad = rules.find(([, value, rule]) => !rule(value))
  if (!bad) return null
  return { ok: false, verb, data: null, code: 'VALIDATION_ERROR', message: `Invalid ${bad[0]}`, details: { reason: 'bad_name' } }
}
