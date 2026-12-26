// The CLI contract harness: an assertive drift check against the installed `cfab` binary, reusing the
// app's own parser and verb map so it validates the contract the invoker depends on. A runnable script, not
// a test gate; `scripts/run-contract-harness.ts` is its entry point.
//
// It targets the fixture store only. The older checks write nothing but a reversible archive/unarchive
// round-trip on it; the test-config, cleanup, executed-hold and epic-bundle checks each write to their own temporary copy
// of it, removed afterwards. The capability probe is informational, and the graceful-degradation check uses a
// verb that is guaranteed never to exist, so neither breaks when the CLI gains or drops a verb.

import { createHash, randomBytes } from 'node:crypto'
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, relative, resolve, sep } from 'node:path'
import { spawnCfab } from './spawn'
import { parseCliOutput, toCliResult, toDataResult, toRoadmapDataResult, toValidateResult, diffValidateIssues, type DataResult } from './envelope'
import { buildMutateArgv, buildMutateStdin, probeCapabilities } from './verbMap'
import type { VerbCapabilityMap } from '../../shared/types/cli'
import type { TestConfig } from '../../shared/types/knowledge'
import { executedHolds } from '../../shared/reviewState'
import { asEpicExportData, asEpicImportPreviewData } from '../../shared/bundleShapes'
import { getFeature } from '../store/loaders/planning'
import { asRoadmapItems, asRoadmapList, asRoadmapLog, asRoadmapView } from '../../shared/roadmapShapes'
import { toRoadmapRead } from '../store/roadmapRead'

export interface HarnessCheckResult {
  id: string
  description: string
  pass: boolean
  detail?: string
  /** A check that could not run against this CLI; it counts as passing. */
  skipped?: boolean
}

export interface HarnessReport {
  cfabDir: string
  checks: HarnessCheckResult[]
  capabilities: VerbCapabilityMap
  allPassed: boolean
}

/** C1: a read view (`list epics`) parses the indented `data{...}` shape. */
async function checkDataShape(cfabDir: string): Promise<HarnessCheckResult> {
  const raw = await spawnCfab(['list', 'epics'], { cfabDir })
  const parsed = parseCliOutput(raw.stdout, 'list epics')
  return {
    id: 'C1-data-shape',
    description: 'A read view (list epics) parses the indented data{...} shape at exit 0',
    pass: raw.exitCode === 0 && parsed.kind === 'data',
    detail: `exitCode=${raw.exitCode} kind=${parsed.kind}`
  }
}

/** C1: `search` parses the compact single-line top-level `results[]` shape. */
async function checkResultsShape(cfabDir: string): Promise<HarnessCheckResult> {
  const raw = await spawnCfab(['search', 'payment', '--mode', 'keyword'], { cfabDir })
  const parsed = parseCliOutput(raw.stdout, 'search')
  const isCompact = !raw.stdout.trim().startsWith('{\n')
  return {
    id: 'C1-results-shape',
    description: 'search parses the compact single-line top-level results[] shape at exit 0',
    pass: raw.exitCode === 0 && parsed.kind === 'results' && isCompact,
    detail: `exitCode=${raw.exitCode} kind=${parsed.kind} compact=${isCompact}`
  }
}

/**
 * C1 + C7 combined into one reversible round-trip against `checkout-v2`
 * (fewer writes against the fixture than a separate check per assertion):
 * a write verb parses the indented `post_cascade{statuses,files_touched}`
 * shape at exit 0 (C1), and a mutation's own `ok:true` is trusted regardless
 * of a surrounding `validate`'s pre-existing drift report (C7) -- also
 * times the write for the C8 warm-mutation-latency budget.
 */
async function checkWriteShapeValidateDiffAndLatency(cfabDir: string): Promise<HarnessCheckResult[]> {
  const results: HarnessCheckResult[] = []
  const beforeRaw = await spawnCfab(['validate'], { cfabDir })
  const before = toValidateResult(beforeRaw, 'validate')

  try {
    const start = Date.now()
    const archiveRaw = await spawnCfab(['archive-epic', 'checkout-v2'], { cfabDir })
    const elapsedMs = Date.now() - start
    const archiveParsed = parseCliOutput(archiveRaw.stdout, 'archive-epic')
    const archiveResult = toCliResult(archiveRaw, 'archive-epic')

    results.push({
      id: 'C1-post_cascade-shape',
      description: 'A write verb (archive-epic) parses the indented post_cascade{statuses,files_touched} shape at exit 0',
      pass: archiveRaw.exitCode === 0 && archiveParsed.kind === 'post_cascade',
      detail: `exitCode=${archiveRaw.exitCode} kind=${archiveParsed.kind}`
    })

    results.push({
      id: 'C8-warm-mutation-latency',
      description: 'A warm spawn + small mutation is under the 500ms C8 budget',
      pass: elapsedMs < 500,
      detail: `elapsedMs=${elapsedMs}`
    })

    const afterRaw = await spawnCfab(['validate'], { cfabDir })
    const after = toValidateResult(afterRaw, 'validate')
    const driftDelta = diffValidateIssues(before, after)

    results.push({
      id: 'C7-validate-diff-not-gate',
      description:
        "A mutation returning ok:true/exit 0 is treated as succeeded even when a surrounding validate reports drift -- the write's own envelope decides success, never a subsequent validate",
      pass: archiveResult.ok === true,
      detail: `write.ok=${archiveResult.ok} preExistingIssues=${before.issues.length} driftDelta=${JSON.stringify(driftDelta)}`
    })
  } finally {
    // Always restore, even if an assertion above threw.
    await spawnCfab(['unarchive-epic', 'checkout-v2'], { cfabDir })
  }

  return results
}

/** C1: `validate` parses the `result{clean,issues[]}` shape. */
async function checkResultShape(cfabDir: string): Promise<HarnessCheckResult> {
  const raw = await spawnCfab(['validate'], { cfabDir })
  const parsed = parseCliOutput(raw.stdout, 'validate')
  return {
    id: 'C1-result-shape',
    description: 'validate parses the indented result{clean,issues[]} shape',
    pass: parsed.kind === 'result',
    detail: `exitCode=${raw.exitCode} kind=${parsed.kind}`
  }
}

/**
 * C2: an exit-1 precondition error (delete-epic while the fixture epic is
 * non-empty) surfaces error.code/details from STDOUT as a typed,
 * safe/expected result -- never read from stderr, never a throw.
 */
async function checkPreconditionError(cfabDir: string): Promise<HarnessCheckResult> {
  const raw = await spawnCfab(['delete-epic', 'checkout-v2'], { cfabDir })
  const result = toCliResult(raw, 'delete-epic')
  return {
    id: 'C2-precondition-error',
    description: 'delete-epic on the non-empty fixture epic surfaces a typed PRECONDITION_ERROR from stdout at exit 1',
    pass: raw.exitCode === 1 && result.ok === false && result.code === 'PRECONDITION_ERROR' && !!result.details,
    detail: JSON.stringify(result)
  }
}

/**
 * C2: a deliberately-malformed invocation (missing required argument to a
 * present verb) is detected as the distinct USAGE_ERROR classification,
 * regardless of whether the installed binary emits it as structured JSON on
 * stdout (exit 5, hardened binary) or as stderr text + exit 2 (older
 * binary) -- classification keys off error.code, never raw exit code.
 */
async function checkUsageError(cfabDir: string): Promise<HarnessCheckResult> {
  const raw = await spawnCfab(['show', 'quest', 'checkout-v2'], { cfabDir })
  const result = toCliResult(raw, 'show quest')
  return {
    id: 'C2-usage-error',
    description: 'A malformed invocation (missing required arg) classifies as the distinct USAGE_ERROR mode, an app-side argv bug, never a store fault',
    pass: result.ok === false && result.code === 'USAGE_ERROR',
    detail: `exitCode=${raw.exitCode} ${JSON.stringify(result)}`
  }
}

/**
 * R5: the graceful-degradation MECHANISM (never a particular verb's
 * current shipped state, which legitimately drifts as D:1 executes) --
 * a synthetic, guaranteed-never-registered verb degrades to a typed
 * UNKNOWN_VERB/unavailable result, never a crash. Also exercises C2's
 * "trust exit 3" assumption.
 */
async function checkGracefulUnknownVerb(cfabDir: string): Promise<HarnessCheckResult> {
  const verb = 'definitely-not-a-real-verb-contract-harness-probe'
  const raw = await spawnCfab([verb], { cfabDir })
  const result = toCliResult(raw, verb)
  return {
    id: 'R5-C2-graceful-unknown-verb',
    description: 'An unregistered verb degrades to a typed UNKNOWN_VERB/unavailable result at exit 3, never a crash',
    pass: raw.exitCode === 3 && result.ok === false && result.code === 'UNKNOWN_VERB' && result.unavailable === true,
    detail: JSON.stringify(result)
  }
}

/** C8/R6: the typeahead (keyword-mode) search path is fast -- generously bounded to absorb CI/sandbox variance while still catching a real regression toward the ~3.6s semantic/hybrid profile. */
async function checkTypeaheadKeywordFast(cfabDir: string): Promise<HarnessCheckResult> {
  const start = Date.now()
  const raw = await spawnCfab(['search', 'checkout', '--mode', 'keyword'], { cfabDir })
  const elapsedMs = Date.now() - start
  return {
    id: 'C8-typeahead-keyword-fast',
    description: 'The typeahead (keyword-mode) search path stays fast, nowhere near the semantic/hybrid cold-load profile',
    pass: raw.exitCode === 0 && elapsedMs < 2000,
    detail: `elapsedMs=${elapsedMs}`
  }
}

const TEMP_PREFIX = 'cfab-harness-'

/**
 * Runs `body` against a fresh copy of the fixture store in its own temp directory, removed afterwards.
 * The removal only ever targets the directory this function just created under the OS temp dir.
 */
async function withStoreCopy<T>(cfabDir: string, body: (copy: string) => Promise<T>): Promise<T> {
  const tempRoot = resolve(tmpdir())
  const workDir = await mkdtemp(join(tempRoot, TEMP_PREFIX))
  const copy = join(workDir, 'store')
  try {
    await cp(cfabDir, copy, { recursive: true })
    return await body(copy)
  } finally {
    if (workDir.startsWith(join(tempRoot, TEMP_PREFIX)) && !workDir.slice(tempRoot.length + 1).includes(sep)) {
      await rm(workDir, { recursive: true, force: true })
    }
  }
}

function failed(id: string, description: string, err: unknown): HarnessCheckResult {
  return { id, description, pass: false, detail: err instanceof Error ? err.message : String(err) }
}

/** C10: `show test-config` returns the six keys the desktop's test-config view passes through. */
async function checkShowTestConfig(cfabDir: string): Promise<HarnessCheckResult> {
  const raw = await spawnCfab(['show', 'test-config', 'atlas-portal'], { cfabDir })
  const result = toDataResult<Record<string, unknown>>(raw, 'show test-config')
  const keys = ['project_id', 'state', 'token', 'config', 'testing', 'error']
  const data = result.data ?? {}
  return {
    id: 'C10-show-test-config',
    description: 'show test-config atlas-portal returns data with project_id, state, token, config, testing and error',
    pass: result.ok && keys.every((key) => key in data),
    detail: `ok=${result.ok} keys=${Object.keys(data).join(',')}`
  }
}

/** C11: a stale base token is refused with the file untouched; the view's own token writes and returns the new one. */
async function checkBaseToken(cfabDir: string): Promise<HarnessCheckResult[]> {
  const staleDescription = 'testconfig set with a stale --base-token is a PRECONDITION_ERROR (stale_base_token) and leaves the file unchanged'
  const freshDescription = "testconfig set with the view's token succeeds and returns extra.extra.token starting sha256:"
  try {
    return await withStoreCopy(cfabDir, async (copy) => {
      const view = toDataResult<{ token: string; config: TestConfig }>(
        await spawnCfab(['show', 'test-config', 'atlas-portal'], { cfabDir: copy }),
        'show test-config'
      )
      const config = view.data?.config ?? {}
      const file = join(copy, 'knowledge', 'projects', 'atlas-portal', 'test-config.json')
      const before = await readFile(file)

      const staleArgs = { projectId: 'atlas-portal', config, baseToken: 'sha256:0' }
      const stale = toCliResult(
        await spawnCfab(buildMutateArgv('testconfig set', staleArgs), { cfabDir: copy, stdin: buildMutateStdin('testconfig set', staleArgs) }),
        'testconfig set'
      )
      const unchanged = Buffer.compare(before, await readFile(file)) === 0

      const freshArgs = { projectId: 'atlas-portal', config, baseToken: view.data?.token ?? 'none' }
      const fresh = toCliResult(
        await spawnCfab(buildMutateArgv('testconfig set', freshArgs), { cfabDir: copy, stdin: buildMutateStdin('testconfig set', freshArgs) }),
        'testconfig set'
      )
      const nested = fresh.extra?.extra as Record<string, unknown> | undefined
      const token = typeof nested?.token === 'string' ? nested.token : ''
      return [
        {
          id: 'C11-stale-base-token',
          description: staleDescription,
          pass: stale.ok === false && stale.code === 'PRECONDITION_ERROR' && stale.details?.reason === 'stale_base_token' && unchanged,
          detail: `code=${stale.code} reason=${String(stale.details?.reason)} unchanged=${unchanged}`
        },
        {
          id: 'C11-base-token-write',
          description: freshDescription,
          pass: fresh.ok === true && token.startsWith('sha256:'),
          detail: `ok=${fresh.ok} token=${token}`
        }
      ]
    })
  } catch (err) {
    return [failed('C11-stale-base-token', staleDescription, err), failed('C11-base-token-write', freshDescription, err)]
  }
}

/** C12: cleaning up a running run needs --force, and --force deletes it; the throwaway run has no worktree. */
async function checkRunCleanup(cfabDir: string): Promise<HarnessCheckResult[]> {
  const gateDescription = 'run cleanup of a running run without flags is a PRECONDITION_ERROR naming --force'
  const forceDescription = 'run cleanup --force deletes the running throwaway run'
  try {
    return await withStoreCopy(cfabDir, async (copy) => {
      const runId = `harness-c12-${randomBytes(4).toString('hex')}`
      const runDir = join(copy, 'factory', 'runs', runId)
      await mkdir(runDir, { recursive: true })
      await writeFile(join(runDir, 'run-state.json'), JSON.stringify({ run_id: runId, status: 'running', phase: 'executing' }, null, 2))

      const gated = toCliResult(await spawnCfab(['run', 'cleanup', runId], { cfabDir: copy }), 'run cleanup')
      const forced = toCliResult(
        await spawnCfab(buildMutateArgv('run cleanup', { runId, force: true }), { cfabDir: copy }),
        'run cleanup'
      )
      return [
        {
          id: 'C12-cleanup-needs-force',
          description: gateDescription,
          pass: gated.ok === false && gated.code === 'PRECONDITION_ERROR' && gated.details?.needs === '--force',
          detail: `code=${gated.code} needs=${String(gated.details?.needs)}`
        },
        {
          id: 'C12-cleanup-force',
          description: forceDescription,
          pass: forced.ok === true,
          detail: `ok=${forced.ok} code=${forced.code ?? ''} ${forced.message ?? ''}`
        }
      ]
    })
  } catch (err) {
    return [failed('C12-cleanup-needs-force', gateDescription, err), failed('C12-cleanup-force', forceDescription, err)]
  }
}

/** C13: the desktop's executed-hold prediction names exactly the runs the CLI's mark-executed refusal blocks on. */
async function checkExecutedHold(cfabDir: string): Promise<HarnessCheckResult> {
  const description = "mark-executed's blocking_runs equal executedHolds() over the same feature.json"
  try {
    return await withStoreCopy(cfabDir, async (copy) => {
      const feature = await getFeature(copy, 'checkout-v2', 'cart-promotions')
      const predicted = feature ? executedHolds(feature).map((hold) => hold.run_id) : []
      const result = toCliResult(
        await spawnCfab(buildMutateArgv('mark-executed', { epicSlug: 'checkout-v2', featureSlug: 'cart-promotions' }), { cfabDir: copy }),
        'mark-executed'
      )
      const blocking = Array.isArray(result.details?.blocking_runs)
        ? (result.details.blocking_runs as Array<{ run_id?: unknown }>).map((run) => String(run.run_id))
        : []
      return {
        id: 'C13-executed-hold',
        description,
        pass:
          result.ok === false &&
          result.code === 'PRECONDITION_ERROR' &&
          predicted.length > 0 &&
          JSON.stringify(predicted) === JSON.stringify(blocking),
        detail: `cli=${JSON.stringify(blocking)} desktop=${JSON.stringify(predicted)}`
      }
    })
  } catch (err) {
    return failed('C13-executed-hold', description, err)
  }
}

/** C14: an epic export and its preview return the shapes the epic dialogs narrow; the bundle sits beside the copy, since export refuses an --out inside the store. */
async function checkEpicBundleShapes(cfabDir: string): Promise<HarnessCheckResult> {
  const description = 'export --epic checkout-v2 --features cart-sync and its import --preview return the epic wire shapes'
  try {
    return await withStoreCopy(cfabDir, async (copy) => {
      const out = join(dirname(copy), 'e.zip')
      const exported = toDataResult<unknown>(
        await spawnCfab(
          buildMutateArgv('export', { kind: 'epic', epic: 'checkout-v2', features: ['cart-sync'], quests: [], out }),
          { cfabDir: copy }
        ),
        'export'
      )
      const previewed = toDataResult<unknown>(
        await spawnCfab(buildMutateArgv('import preview', { file: out }), { cfabDir: copy }),
        'import preview'
      )
      const exportOk = exported.ok && asEpicExportData(exported.data) !== null
      const previewOk = previewed.ok && asEpicImportPreviewData(previewed.data) !== null
      return {
        id: 'C14-epic-bundle-shapes',
        description,
        pass: exportOk && previewOk,
        detail: `export ok=${exported.ok} shape=${exportOk} preview ok=${previewed.ok} shape=${previewOk}`
      }
    })
  } catch (err) {
    return failed('C14-epic-bundle-shapes', description, err)
  }
}

const ROADMAP_CHECKS: readonly (readonly [string, string])[] = [
  ['C15-list-roadmaps', '[R3-T1] C15: list roadmaps lists the fixture roadmaps with release-2\'s counts'],
  ['C16-show-roadmap', '[R3-T2] C16: show roadmap checkout-v2 release-2 gives every item its derived status, column and cell'],
  ['C17-show-roadmap-log', '[R3-T3] C17: show roadmap-log checkout-v2 release-2 gives three entries newest first'],
  ['C18-show-feature-roadmap-items', '[R3-T4] C18: show feature gives cart-promotions its one roadmap item and cart-wishlist none'],
  ['C19-roadmap-not-found', '[R3-T5] C19: an unknown roadmap reads as not_found with the roadmap list'],
  ['C20-roadmap-invalid', '[R3-T6] C20: a roadmap naming an unknown lane reads as invalid and lists as valid false'],
  ['C21-roadmap-read-only', '[R3-T7] C21: the roadmap reads change no planning file']
]

export const ROADMAP_SKIP_DETAIL = 'this cfab has no roadmap verbs; run with --cli <a cfab built from cfab-v2/epic-roadmaps>'

/** C15-C21 reported as skipped when `list roadmaps` shows this CLI has no roadmap verbs, else null. */
export function skippedRoadmapChecks(listResult: DataResult<unknown>): HarnessCheckResult[] | null {
  if (listResult.ok || (listResult.code !== 'UNKNOWN_VERB' && listResult.code !== 'USAGE_ERROR')) return null
  return ROADMAP_CHECKS.map(([id, description]) => ({ id, description, pass: true, skipped: true, detail: ROADMAP_SKIP_DETAIL }))
}

export function allChecksPassed(checks: readonly HarnessCheckResult[]): boolean {
  return checks.every((c) => c.pass)
}

/** The runner's last line; skips are counted apart from passes. */
export function harnessSummaryLine(checks: readonly HarnessCheckResult[]): string {
  const skipped = checks.filter((c) => c.skipped).length
  const passed = checks.filter((c) => c.pass && !c.skipped).length
  return `${passed}/${checks.length} checks passed (${skipped} skipped)`
}

export function harnessCheckLines(check: HarnessCheckResult, verbose = false): string[] {
  if (check.skipped) return [`[SKIP] ${check.id} -- ${check.description} -- ${check.detail ?? ''}`]
  const lines = [`[${check.pass ? 'PASS' : 'FAIL'}] ${check.id} -- ${check.description}`]
  if (!check.pass || verbose) lines.push(`         ${check.detail ?? ''}`)
  return lines
}

async function hashTree(root: string): Promise<Map<string, string>> {
  const hashes = new Map<string, string>()
  const walk = async (dir: string): Promise<void> => {
    for (const entry of await readdir(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name)
      if (entry.isDirectory()) await walk(path)
      else if (entry.isFile()) hashes.set(relative(root, path), createHash('sha256').update(await readFile(path)).digest('hex'))
    }
  }
  await walk(root)
  return hashes
}

function sameHashes(a: Map<string, string>, b: Map<string, string>): boolean {
  return a.size === b.size && [...a].every(([path, hash]) => b.get(path) === hash)
}

async function readView(copy: string, argv: string[], verb: string): Promise<DataResult<unknown>> {
  return toRoadmapDataResult<unknown>(await spawnCfab(argv, { cfabDir: copy }), verb)
}

function assertCheck(condition: boolean, message: string): void {
  if (!condition) throw new Error(message)
}

const RELEASE_2_COUNTS = {
  items: 11,
  by_status: { landed: 3, ready_to_run: 2, in_planning: 1, startable: 1, waiting: 1, idea: 2, parked: 1 },
  by_column: { landed: 3, now: 2, next: 3, after: 1, later: 2 },
  open_asks: 2,
  documents: 3
}

const RELEASE_2_CELLS: Record<string, [string, string, number]> = {
  C1: ['landed', 'landed', 0], P1: ['landed', 'landed', 0], O0: ['landed', 'landed', 0],
  C2: ['ready_to_run', 'now', 0], C3: ['startable', 'now', 1], C4: ['waiting', 'next', 0],
  P2: ['ready_to_run', 'next', 0], O1: ['in_planning', 'next', 0], P3: ['parked', 'after', 0],
  O2: ['idea', 'later', 0], O3: ['idea', 'later', 1]
}

async function checkListRoadmaps(copy: string): Promise<string> {
  const list = asRoadmapList((await readView(copy, ['list', 'roadmaps'], 'list roadmaps')).data)
  assertCheck(list !== null, 'list roadmaps did not narrow')
  const slugs = (epic: string): string[] => (list ?? []).filter((e) => e.epic === epic).map((e) => e.slug)
  assertCheck(JSON.stringify(slugs('checkout-v2')) === '["ops-backlog","release-2"]', `checkout-v2 lists ${JSON.stringify(slugs('checkout-v2'))}`)
  assertCheck(slugs('loyalty-program').length === 0, 'loyalty-program lists a roadmap')
  const release = (list ?? []).find((e) => e.slug === 'release-2')
  assertCheck(release?.valid === true && JSON.stringify(release.counts) === JSON.stringify(RELEASE_2_COUNTS),
    `release-2 counts ${JSON.stringify(release?.valid ? release.counts : release)}`)
  const ops = (list ?? []).find((e) => e.slug === 'ops-backlog')
  assertCheck(ops?.valid === true && ops.status === 'archived', 'ops-backlog is not archived')
  return 'checkout-v2: ops-backlog, release-2; release-2 counts match'
}

async function checkShowRoadmap(copy: string): Promise<string> {
  const view = asRoadmapView((await readView(copy, ['show', 'roadmap', 'checkout-v2', 'release-2'], 'show roadmap')).data)
  assertCheck(view !== null, 'show roadmap did not narrow')
  if (!view) return ''
  assertCheck(JSON.stringify(view.columns) === '["landed","now","next","after","later"]', `columns ${JSON.stringify(view.columns)}`)
  const cells = Object.fromEntries(view.items.map((item) => [item.id, [item.status, item.column, item.cell_index]]))
  assertCheck(JSON.stringify(cells) === JSON.stringify(RELEASE_2_CELLS), `cells ${JSON.stringify(cells)}`)
  const item = (id: string) => view.items.find((entry) => entry.id === id)
  assertCheck(item('O0')?.feature_status === null, 'O0 has a feature_status')
  assertCheck(JSON.stringify(item('C4')?.blocked_by) === '["C2"]', `C4.blocked_by ${JSON.stringify(item('C4')?.blocked_by)}`)
  assertCheck(item('C2')?.factory_run?.run_id === 'run-0147', `C2.factory_run ${JSON.stringify(item('C2')?.factory_run)}`)
  const latest = item('P2')?.latest_run
  assertCheck(latest?.run_id === 'run-0149' && latest.sign_off?.outcome === 'blocked', `P2.latest_run ${JSON.stringify(latest)}`)
  return 'every item matches'
}

async function checkShowRoadmapLog(copy: string): Promise<string> {
  const log = asRoadmapLog((await readView(copy, ['show', 'roadmap-log', 'checkout-v2', 'release-2'], 'show roadmap-log')).data)
  assertCheck(log !== null, 'show roadmap-log did not narrow')
  assertCheck(log?.total === 3, `total ${log?.total}`)
  assertCheck(JSON.stringify(log?.entries.map((e) => e.seq)) === '[3,2,1]', `seq ${JSON.stringify(log?.entries.map((e) => e.seq))}`)
  const second = log?.entries.find((e) => e.seq === 2)
  assertCheck(second?.absorbed[0]?.run_id === 'run-0161', `absorbed ${JSON.stringify(second?.absorbed)}`)
  return 'total 3, seq 3, 2, 1'
}

async function checkShowFeatureItems(copy: string): Promise<string> {
  const promotions = asRoadmapItems((await readView(copy, ['show', 'feature', 'checkout-v2', 'cart-promotions'], 'show feature')).data)
  const expected = [{
    roadmap: 'release-2', roadmap_name: 'Release 2', item: 'C2', title: 'Promotions', lane: 'cart',
    lane_name: 'Cart', horizon: 'now', status: 'ready_to_run', column: 'now'
  }]
  assertCheck(JSON.stringify(promotions?.items) === JSON.stringify(expected), `cart-promotions items ${JSON.stringify(promotions?.items)}`)
  assertCheck(JSON.stringify(promotions?.issues) === '[]', `cart-promotions issues ${JSON.stringify(promotions?.issues)}`)
  const wishlist = asRoadmapItems((await readView(copy, ['show', 'feature', 'checkout-v2', 'cart-wishlist'], 'show feature')).data)
  assertCheck(JSON.stringify(wishlist?.items) === '[]', `cart-wishlist items ${JSON.stringify(wishlist?.items)}`)
  return 'cart-promotions: C2; cart-wishlist: none'
}

async function checkRoadmapNotFound(copy: string): Promise<string> {
  const result = await readView(copy, ['show', 'roadmap', 'checkout-v2', 'nope'], 'show roadmap')
  const available = result.details?.available_roadmaps
  assertCheck(!result.ok && Array.isArray(available) && available.includes('release-2'), `details ${JSON.stringify(result.details)}`)
  const read = toRoadmapRead(result, asRoadmapView)
  assertCheck(read.state === 'not_found' && read.availableKind === 'roadmaps', `read ${JSON.stringify(read)}`)
  return `available_roadmaps ${JSON.stringify(available)}`
}

async function checkRoadmapInvalid(copy: string): Promise<string> {
  await writeFile(join(copy, 'planning', 'epics', 'checkout-v2', 'roadmaps', 'broken', 'roadmap.json'), `${JSON.stringify({
    schema_version: 1,
    slug: 'broken',
    name: 'Broken',
    summary: null,
    status: 'active',
    created_at: '2026-08-01T09:00:00Z',
    updated_at: '2026-08-01T09:00:00Z',
    lanes: [{ id: 'a', name: 'A', subtitle: null }],
    items: [{ id: 'X1', title: 'Stray', lane: 'nowhere', horizon: 'later', order: 0, depends_on: [], soft_depends_on: [], stub_status: 'idea' }],
    asks: []
  }, null, 2)}\n`)
  const shown = await readView(copy, ['show', 'roadmap', 'checkout-v2', 'broken'], 'show roadmap')
  const problems = Array.isArray(shown.details?.problems) ? (shown.details.problems as { reason?: unknown }[]) : []
  assertCheck(shown.code === 'INTEGRITY_ERROR' && problems.some((p) => p.reason === 'unknown_lane'), `show ${shown.code} ${JSON.stringify(shown.details)}`)
  assertCheck(toRoadmapRead(shown, asRoadmapView).state === 'invalid', 'toRoadmapRead is not invalid')
  const list = asRoadmapList((await readView(copy, ['list', 'roadmaps'], 'list roadmaps')).data) ?? []
  assertCheck(list.some((e) => e.epic === 'checkout-v2' && e.slug === 'broken' && e.valid === false), 'list roadmaps has no invalid broken entry')
  return 'INTEGRITY_ERROR unknown_lane; listed valid false'
}

/** C15-C21: the roadmap read views against one copy of the fixture, or seven skips on a CLI without them. */
async function checkRoadmaps(cfabDir: string): Promise<HarnessCheckResult[]> {
  const skipped = skippedRoadmapChecks(await readView(cfabDir, ['list', 'roadmaps'], 'list roadmaps'))
  if (skipped) return skipped
  const results = new Map<string, HarnessCheckResult>()
  const run = async (index: number, body: () => Promise<string>): Promise<void> => {
    const [id, description] = ROADMAP_CHECKS[index]
    try {
      results.set(id, { id, description, pass: true, detail: await body() })
    } catch (err) {
      results.set(id, failed(id, description, err))
    }
  }
  try {
    await withStoreCopy(cfabDir, async (copy) => {
      const planning = join(copy, 'planning')
      const before = await hashTree(planning)
      await run(0, () => checkListRoadmaps(copy))
      await run(1, () => checkShowRoadmap(copy))
      await run(2, () => checkShowRoadmapLog(copy))
      await run(3, () => checkShowFeatureItems(copy))
      await run(4, () => checkRoadmapNotFound(copy))
      await run(6, async () => {
        assertCheck(sameHashes(before, await hashTree(planning)), 'a planning file changed')
        return `${before.size} files unchanged`
      })
      await mkdir(join(planning, 'epics', 'checkout-v2', 'roadmaps', 'broken'), { recursive: true })
      await run(5, () => checkRoadmapInvalid(copy))
    })
  } catch (err) {
    for (const [id, description] of ROADMAP_CHECKS) if (!results.has(id)) results.set(id, failed(id, description, err))
  }
  return ROADMAP_CHECKS.map(([id, description]) => results.get(id) ?? failed(id, description, 'did not run'))
}

/**
 * Runs every check against `cfabDir` and probes verb-map availability.
 * Never throws: a spawn/parse failure inside a single check surfaces as
 * that check's own `pass:false`, not an exception that aborts the run.
 */
export async function runContractHarness(cfabDir: string): Promise<HarnessReport> {
  const checks: HarnessCheckResult[] = []

  checks.push(await checkDataShape(cfabDir))
  checks.push(await checkResultsShape(cfabDir))
  checks.push(await checkResultShape(cfabDir))
  checks.push(...(await checkWriteShapeValidateDiffAndLatency(cfabDir)))
  checks.push(await checkPreconditionError(cfabDir))
  checks.push(await checkUsageError(cfabDir))
  checks.push(await checkGracefulUnknownVerb(cfabDir))
  checks.push(await checkTypeaheadKeywordFast(cfabDir))
  checks.push(await checkShowTestConfig(cfabDir))
  checks.push(...(await checkBaseToken(cfabDir)))
  checks.push(...(await checkRunCleanup(cfabDir)))
  checks.push(await checkExecutedHold(cfabDir))
  checks.push(await checkEpicBundleShapes(cfabDir))
  checks.push(...(await checkRoadmaps(cfabDir)))

  const capabilities = await probeCapabilities(cfabDir)

  return { cfabDir, checks, capabilities, allPassed: allChecksPassed(checks) }
}
