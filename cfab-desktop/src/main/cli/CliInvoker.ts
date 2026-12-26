// CliInvoker (RD d5-cli-invoker R1/R4/R5) -- the sole main-process gateway
// for every `~/.cfab` mutation this app performs. Orchestrates the pieces
// landed by earlier steps: resolves the store root (same SettingsStore
// cfab-dir override + `CFAB_DIR` convention D:3/D:4 already use),
// builds typed argv via `verbMap.ts`, spawns via `spawn.ts` (the ONE
// `child_process` call site), routes `mutate` through `queue.ts`'s
// one-writer FIFO while `query`/`listBranches`/`capabilities` bypass it
// entirely, and maps every outcome to a typed result via `envelope.ts` --
// never a throw. The renderer reaches this exclusively through the typed
// `window.cfab.cli.*` preload surface (`cliHandlers.ts` + `preload/
// index.ts`); no other main-process code spawns `cfab`.

import { randomUUID } from 'node:crypto'
import { spawnCfab } from './spawn'
import { toCliResult, toQueryResult, toValidateResult, toDataResult, toRoadmapDataResult, diffValidateIssues, type DataResult } from './envelope'
import { MutationQueue } from './queue'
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
import type { CliProgressPayload } from '../../shared/ipc'
import type { ContextOverviewData, ContextStatusData } from './contextTypes'
import type { CliProjectListEntry } from './projectTypes'
import { isEpicArg, isFeatureArg, isRoadmapSlug } from '../../shared/roadmap/roadmapIds'

/**
 * Upper bound (ms) for a warm mutation or a keyword-mode query (RD R6 C8:
 * ~140-180ms warm profile, ~2.8x headroom under the 500ms budget) -- well
 * short of the deep-search budget below, so a hung keyword-path spawn is
 * reaped promptly rather than blocking behind semantic/hybrid's worst case.
 */
const WARM_OP_TIMEOUT_MS = 10_000

/** Bounds a hung long-running verb (a branch switch or fork, an export or an import) so it cannot wedge the queue. */
const LONG_OP_TIMEOUT_MS = 600_000

/**
 * Upper bound (ms) for a non-typeahead deep search (RD R6: semantic/hybrid
 * cold-loads the embedding model at ~3.6s/spawn) -- generous enough that a
 * legitimate cold semantic/hybrid call is never mistaken for a hang.
 */
const DEEP_SEARCH_TIMEOUT_MS = 15_000

/** `setup --check` reads every deployed file; a slow disk must not be mistaken for a hang. */
export const SETUP_CHECK_TIMEOUT_MS = 30_000
export const SETUP_RUN_TIMEOUT_MS = LONG_OP_TIMEOUT_MS
export const SETUP_PROGRESS_MESSAGE = 'Setting up CFAB for this account'

export interface CliInvokerDeps {
  /** Resolves the current store root -- called fresh on every invocation, mirroring StoreReader/WatcherService's own `getCfabDir` convention so a live `SettingsStore.set({cfabDirOverride})` takes effect on the very next call, no restart needed. */
  getCfabDir: () => Promise<string>
  /**
   * Long-op interim state for the StatusBar spinner (RD R9). CliInvoker
   * never reaches into a renderer/window registry itself; the caller
   * (`main/index.ts`) wires this to `cliHandlers.ts`'s `broadcastCliProgress`.
   * Omit to run with no progress emission (e.g. the contract harness, which
   * has no renderer to spin a spinner for).
   */
  onProgress?: (payload: CliProgressPayload) => void
  /** Runs after a successful `branch switch`: the switch moves the store symlink, which the manifest watch cannot observe by itself. */
  onBranchSwitched?: () => Promise<void>
  /** Replaces `spawnCfab`, so the system harness can record calls without starting a process. */
  spawn?: typeof spawnCfab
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

  /** `cli.mutate` (R4: serialized, one writer at a time, submission order). */
  async mutate<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): Promise<CliResult> {
    return this.queue.enqueue(() => this.runMutate(verb, args))
  }

  private async runMutate<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): Promise<CliResult> {
    const cfabDir = await this.deps.getCfabDir()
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
   * `cli.query` (R4: concurrent, never serialized behind a write).
   *
   * R6 HARD typeahead gate: `opts.allowDeepSearch` must be explicitly
   * `true` for `opts.mode` to take effect at all -- omitted/`false` FORCES
   * `--mode keyword` regardless of what `mode` says, so a typeahead call
   * site structurally cannot reach `semantic`/`hybrid` (~3.6s/spawn) no
   * matter what it passes. This is enforced here, on the trusted
   * main-process side, not left to renderer-side caller discipline.
   */
  async query(q: string, opts: CliQueryOpts = {}): Promise<QueryResult> {
    const cfabDir = await this.deps.getCfabDir()
    const mode = opts.allowDeepSearch ? (opts.mode ?? 'keyword') : 'keyword'
    // W2: build the options FIRST, then place the free-text query LAST after
    // a `--` end-of-options sentinel. Typed-args discipline (R1) already
    // prevents *shell* interpretation, but Click still parses a leading-`-`
    // positional (a palette/deep-search query like `-foo` or `--verbose`) as
    // an *option*, degrading a literal-text search to a USAGE_ERROR instead
    // of searching for that text. Verified against the installed binary:
    // `cfab search --mode keyword -- --foo` searches the literal "--foo"
    // (ok:true), where `cfab search --foo` returns a USAGE_ERROR (exit 5).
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

  /** `cli.listBranches` (R4: concurrent). */
  async listBranches(): Promise<BranchInfo[]> {
    const cfabDir = await this.deps.getCfabDir()
    return fetchBranches(cfabDir)
  }

  /**
   * `cli.capabilities` (R5: concurrent) -- the runtime verb-availability
   * probe, memoized as a shared promise. Capability availability is a
   * binary-install-time fact (`useCliCapabilities`'s own contract), yet the
   * probe costs 58 concurrent `--help` spawns (~1.3s of saturated cores) --
   * un-memoized, every consumer mount re-paid that in full. Memoizing the
   * PROMISE (not the resolved map) also dedups concurrent first callers
   * onto one in-flight probe. Keyed on the resolved cfabDir so a live
   * `cfabDirOverride` change still re-probes on the next call (the
   * `getCfabDir` convention above); a rejected probe is evicted so the
   * next call retries instead of caching the failure for the app's
   * lifetime. A CLI reinstall while the app runs is NOT detected -- the
   * map refreshes on relaunch, consistent with "install-time fact".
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

  /**
   * Read-only `validate` call (R7), never enqueued (it never mutates).
   * Standalone convenience for a caller that wants a raw drift snapshot.
   */
  async runValidate(): Promise<ValidateResult> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['validate'], { cfabDir })
    return toValidateResult(raw, 'validate')
  }

  /**
   * Optional validate-diff-not-gate helper (R7): runs `validate` before and
   * after a mutation and returns the NEW issues the write introduced
   * (never treating pre-existing drift as caused by this write). `result.
   * ok` is ALWAYS the mutation's own envelope (`this.mutate`'s outcome) --
   * `driftDelta` is a separate, purely advisory signal that never feeds
   * back into it. Not a mandated flow (C7 makes a self-check unnecessary);
   * provided for a caller that wants the advisory anyway.
   */
  async validateAroundMutation<V extends CliMutateVerb>(
    verb: V,
    args: CliMutateArgsMap[V]
  ): Promise<{ result: CliResult; driftDelta: string[] }> {
    const before = await this.runValidate()
    const result = await this.mutate(verb, args)
    const after = await this.runValidate()
    return { result, driftDelta: diffValidateIssues(before, after) }
  }

  /**
   * Read-only `context status` call (R-C1, d16-desktop-punch-list) -- the
   * per-project git-commit-behind freshness source `getStaleness`
   * (`loaders/knowledge.ts`) maps into the app's frozen `StalenessResponse`
   * shape. Never enqueued (never mutates), mirrors `runValidate`'s
   * standalone convention.
   */
  async getContextStatus(): Promise<DataResult<ContextStatusData>> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(['context', 'status'], { cfabDir })
    return toDataResult<ContextStatusData>(raw, 'context status')
  }

  /**
   * Read-only `context overview --with-staleness` call (R-C1) -- the
   * per-SYSTEM staleness source `getStaleness` folds into
   * `StalenessResponse.systems`. A separate spawn from `getContextStatus`
   * (the CLI has no single verb returning both project- and system-level
   * freshness together); acceptable here since `getStaleness` is a
   * project-overview-open read, never a poll.
   */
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

  private async readView(verb: string, argv: string[]): Promise<DataResult<unknown>> {
    const cfabDir = await this.deps.getCfabDir()
    const raw = await this.spawn(argv, { cfabDir, timeoutMs: WARM_OP_TIMEOUT_MS })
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

  /**
   * Read-only `list projects` call (R-H1, d16-desktop-punch-list) -- the
   * CLI-resolved project root allow-list `SourceWatcherManager`/
   * `OpenFileWatcherManager` (`main/watch/sourceWatcher.ts`) validate a
   * watch/file-watch request's `root`/`absolutePath` against, tightening
   * the pre-R-H1 "any existing absolute directory outside the store"
   * interim guard. Never enqueued (never mutates).
   */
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
