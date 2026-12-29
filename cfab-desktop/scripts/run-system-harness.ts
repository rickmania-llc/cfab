/**
 * Logic checks for the app's system layer: which `cfab` it runs, the session PATH, account setup,
 * the attention list and the About details. Plain Node with stand-ins: it starts no app, no Electron
 * and no real `cfab`, and writes only under its own temporary folders.
 *
 * Usage: npx tsx scripts/run-system-harness.ts    (exit 0 = every check passed)
 */

import assert from 'node:assert/strict'
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  getCliExecutable,
  resolveCliExecutable,
  sessionEnvironment,
  setCliExecutable,
  type CliExecutable
} from '../src/main/cli/cliPath'
import { CliInvoker } from '../src/main/cli/CliInvoker'
import type { SpawnCliOptions, SpawnResult } from '../src/main/cli/spawn'
import type { CliProgressPayload } from '../src/shared/ipc'
import type { SystemInfo } from '../src/shared/types/system'
import { SetupService, SETUP_STATE_FILE } from '../src/main/system/SetupService'
import { decideSetup, OVERRIDE_NEEDS_MIGRATION, parseSetupCheck, type SetupCheck } from '../src/main/system/setupPolicy'
import { computeAttention, type AttentionInput } from '../src/main/system/attention'
import { parseCliVersion, readBuildInfo } from '../src/main/system/buildInfo'
import { findPathCli } from '../src/main/system/pathCli'
import { isPathCliFlagged } from '../src/shared/pathCliFlag'
import { buildAboutCopyText, prerequisitesChecked } from '../src/shared/aboutText'
import { usageChecks } from './checks/usage'

interface Check { id: string; description: string; pass: boolean; detail?: string }
type Definition = [string, () => void | Promise<void>]

async function runChecks(definitions: Definition[]): Promise<Check[]> {
  const checks: Check[] = []
  for (const [name, check] of definitions) {
    const match = /^\[([^\]]+)\]\s*(.*)$/.exec(name)
    const id = match ? match[1] : name
    const description = match ? match[2] : name
    try {
      await check()
      checks.push({ id, description, pass: true })
    } catch (error) {
      checks.push({ id, description, pass: false, detail: error instanceof Error ? error.message : String(error) })
    }
  }
  return checks
}

const DESKTOP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const RES = '/opt/CFAB Desktop/resources'
const BUNDLED = '/opt/CFAB Desktop/resources/cfab-cli/cfab'
const BUNDLED_DIR = '/opt/CFAB Desktop/resources/cfab-cli'
const SANDBOX_CLI = '/tmp/sb/venv/bin/cfab'
const BARE = { executable: 'cfab', bundled: false }
const only = (...paths: string[]) => (path: string): boolean => paths.includes(path)
const always = (): boolean => true
const never = (): boolean => false

function cliPathChecks(): Definition[] {
  return [
    ['[R3-T10] the process-wide holder defaults to the bare name, not bundled', () => {
      assert.deepEqual(getCliExecutable(), BARE)
    }],
    ['[R3-T1] packaged with the bundled file present resolves to its absolute path', () => {
      assert.deepEqual(resolveCliExecutable({ packaged: true, resourcesPath: RES, env: {}, exists: only(BUNDLED) }),
        { executable: BUNDLED, bundled: true })
    }],
    ['[R3-T2] packaged without the bundled file falls back to the bare name', () => {
      assert.deepEqual(resolveCliExecutable({ packaged: true, resourcesPath: RES, env: {}, exists: never }), BARE)
    }],
    ['[R3-T3] not packaged with the override naming an existing absolute file uses it', () => {
      assert.deepEqual(resolveCliExecutable({
        packaged: false, resourcesPath: RES, env: { CFAB_DESKTOP_CLI: SANDBOX_CLI }, exists: only(SANDBOX_CLI)
      }), { executable: SANDBOX_CLI, bundled: true })
    }],
    ['[R3-T4] not packaged with the override unset uses the bare name', () => {
      assert.deepEqual(resolveCliExecutable({ packaged: false, resourcesPath: RES, env: {}, exists: always }), BARE)
    }],
    ['[R3-T5] a relative override is ignored', () => {
      assert.deepEqual(resolveCliExecutable({
        packaged: false, resourcesPath: RES, env: { CFAB_DESKTOP_CLI: 'venv/bin/cfab' }, exists: always
      }), BARE)
    }],
    ['[R3-T6] an override naming a missing file is ignored', () => {
      assert.deepEqual(resolveCliExecutable({
        packaged: false, resourcesPath: RES, env: { CFAB_DESKTOP_CLI: '/tmp/sb/missing/cfab' }, exists: never
      }), BARE)
    }],
    ['[R3-T7] an empty override is treated as unset', () => {
      assert.deepEqual(resolveCliExecutable({
        packaged: false, resourcesPath: RES, env: { CFAB_DESKTOP_CLI: '' }, exists: always
      }), BARE)
    }],
    ['[R3-T8] a packaged app ignores the override when the bundled file is present', () => {
      assert.deepEqual(resolveCliExecutable({
        packaged: true, resourcesPath: RES, env: { CFAB_DESKTOP_CLI: SANDBOX_CLI }, exists: only(BUNDLED, SANDBOX_CLI)
      }), { executable: BUNDLED, bundled: true })
    }],
    ['[R3-T9] a packaged app ignores the override when the bundled file is missing', () => {
      assert.deepEqual(resolveCliExecutable({
        packaged: true, resourcesPath: RES, env: { CFAB_DESKTOP_CLI: SANDBOX_CLI }, exists: only(SANDBOX_CLI)
      }), BARE)
    }],
    ['[R3-T11] the holder returns what was set', () => {
      const previous = getCliExecutable()
      try {
        setCliExecutable({ executable: BUNDLED, bundled: true })
        assert.deepEqual(getCliExecutable(), { executable: BUNDLED, bundled: true })
      } finally {
        setCliExecutable(previous)
      }
    }],
    ['[R3-T12] with a bundled CLI its folder becomes the first PATH entry', () => {
      const env = sessionEnvironment({ executable: BUNDLED, bundled: true },
        { PATH: '/usr/local/bin:/usr/bin', HOME: '/home/a', FOO: 'bar' })
      assert.equal(env.PATH, `${BUNDLED_DIR}:/usr/local/bin:/usr/bin`)
    }],
    ['[R3-T13] the rest of the session environment is unchanged', () => {
      const input = { PATH: '/usr/local/bin:/usr/bin', HOME: '/home/a', FOO: 'bar' }
      const env = sessionEnvironment({ executable: BUNDLED, bundled: true }, input)
      assert.deepEqual(Object.keys(env).sort(), ['FOO', 'HOME', 'PATH'])
      assert.equal(env.HOME, '/home/a')
      assert.equal(env.FOO, 'bar')
      assert.equal(input.PATH, '/usr/local/bin:/usr/bin')
    }],
    ['[R3-T14] a folder that is already first is not added twice', () => {
      const env = sessionEnvironment({ executable: BUNDLED, bundled: true }, { PATH: `${BUNDLED_DIR}:/usr/bin` })
      assert.equal(env.PATH, `${BUNDLED_DIR}:/usr/bin`)
    }],
    ['[R3-T15] the folder present later in PATH is still put first, keeping the other entries in order', () => {
      const env = sessionEnvironment({ executable: BUNDLED, bundled: true }, { PATH: `/usr/bin:${BUNDLED_DIR}:/bin` })
      const entries = (env.PATH ?? '').split(':')
      assert.equal(entries[0], BUNDLED_DIR)
      const rest = entries.slice(1)
      assert.ok(rest.indexOf('/usr/bin') >= 0 && rest.indexOf('/usr/bin') < rest.indexOf('/bin'), env.PATH)
    }],
    ['[R3-T16] an absent or empty PATH yields only the bundled folder, with no empty entry', () => {
      assert.equal(sessionEnvironment({ executable: BUNDLED, bundled: true }, {} as Record<string, string>).PATH, BUNDLED_DIR)
      assert.equal(sessionEnvironment({ executable: BUNDLED, bundled: true }, { PATH: '' }).PATH, BUNDLED_DIR)
    }],
    ['[R3-T17] without a bundled CLI the environment is returned unchanged', () => {
      const input = { PATH: '/usr/local/bin:/usr/bin', HOME: '/home/a' }
      assert.deepEqual(sessionEnvironment(BARE, input), { PATH: '/usr/local/bin:/usr/bin', HOME: '/home/a' })
    }]
  ]
}


// A stand-in for every `cfab` the invoker would start: answers are queued per kind of call, and every
// call is logged with its arguments, options and start and end order.
interface Answer {
  stdout?: string
  exitCode?: number
  stderr?: string
  timedOut?: boolean
  reject?: string
  gate?: Promise<void>
}
interface SpawnCall { argv: string[]; options: SpawnCliOptions; env: Record<string, string | undefined> }

const ALL_PRESENT = {
  claude: { present: true, path: '/usr/bin/claude' },
  codex: { present: true, path: '/usr/bin/codex' },
  agy: { present: true, path: '/usr/bin/agy' },
  git: { present: true, path: '/usr/bin/git' },
  python3: { present: true, path: '/usr/bin/python3' }
}

function checkAnswer(
  state: string,
  extra: { inFlight?: string[]; storeState?: string; storeReason?: string | null; origin?: string; migrationNeeded?: boolean } = {}
): Answer {
  const data = {
    state,
    store: {
      state: extra.storeState ?? 'branch',
      reason: extra.storeReason ?? null,
      migration: { needed: extra.migrationNeeded ?? false, blockers: [] }
    },
    record: state === 'never_set_up' ? null : {
      cli_version: '0.2.2', deployed_at: '2026-11-01T00:00:00Z', payload: { origin: extra.origin ?? 'package', commit: 'abc1234' }
    },
    differences: state === 'drifted' ? [{ component: 'claude', path: '/home/a/.claude/agents/x.md', kind: 'modified' }] : [],
    prerequisites: ALL_PRESENT,
    in_flight_runs: extra.inFlight ?? []
  }
  return { stdout: JSON.stringify({ ok: true, verb: 'setup', data }), exitCode: 0 }
}
function runAnswer(store = 'unchanged'): Answer {
  return {
    stdout: JSON.stringify({ ok: true, verb: 'setup', post_cascade: { statuses: { store, claude: 'deployed' }, files_touched: [], written: 3, removed: 0 } }),
    exitCode: 0
  }
}
function errorAnswer(code: string, message: string, details: Record<string, unknown> = {}): Answer {
  return { stdout: JSON.stringify({ ok: false, verb: 'setup', error: { code, message, details } }), exitCode: 1 }
}

class FakeCli {
  readonly calls: SpawnCall[] = []
  readonly log: string[] = []
  private readonly answers: Record<'check' | 'run' | 'other', Answer[]>

  constructor(answers: Partial<Record<'check' | 'run' | 'other', Answer[]>>) {
    this.answers = { check: answers.check ?? [], run: answers.run ?? [runAnswer()], other: answers.other ?? [] }
  }

  count(kind: 'check' | 'run'): number {
    return this.calls.filter((call) => kindOf(call.argv) === kind).length
  }

  readonly spawn = async (argv: string[], options: SpawnCliOptions = {}): Promise<SpawnResult> => {
    const kind = kindOf(argv)
    const env = { ...(options.env ?? {}), CFAB_DIR: options.cfabDir }
    this.calls.push({ argv, options, env })
    const n = this.calls.length
    this.log.push(`start:${kind}:${n}`)
    const queue = this.answers[kind]
    const answer = (queue.length > 1 ? queue.shift() : queue[0]) ?? { stdout: '', exitCode: 0 }
    try {
      if (answer.gate) await answer.gate
      await new Promise((resolve) => setTimeout(resolve, 5))
      if (answer.reject) throw new Error(answer.reject)
      return { stdout: answer.stdout ?? '', stderr: answer.stderr ?? '', exitCode: answer.exitCode ?? 0, timedOut: answer.timedOut }
    } finally {
      this.log.push(`end:${kind}:${n}`)
    }
  }
}
function kindOf(argv: string[]): 'check' | 'run' | 'other' {
  if (argv[0] === 'setup') return argv.includes('--check') ? 'check' : 'run'
  return 'other'
}

async function until(condition: () => boolean, ms = 2000): Promise<boolean> {
  const deadline = Date.now() + ms
  while (!condition()) {
    if (Date.now() > deadline) return false
    await new Promise((resolve) => setTimeout(resolve, 2))
  }
  return true
}

function gate(): { promise: Promise<void>; open: () => void } {
  let open = (): void => {}
  const promise = new Promise<void>((resolve) => { open = resolve })
  return { promise, open }
}

const TEMP_DIRS: string[] = []
const RECORDED_AT = '2026-11-01T00:00:00Z'

interface World {
  dir: string
  fake: FakeCli
  invoker: CliInvoker
  service: SetupService
  progress: CliProgressPayload[]
  order: string[]
  changed: SystemInfo[]
  statePath: string
  state(): Promise<Record<string, unknown> | null>
  stateText(): Promise<string | null>
}

async function world(options: {
  check?: Answer[]
  run?: Answer[]
  other?: Answer[]
  cli?: CliExecutable
  recorded?: string
  stateText?: string
  dir?: string
  cfabDir?: string
  overridden?: boolean | 'unreadable'
}): Promise<World> {
  const dir = options.dir ?? await mkdtemp(join(tmpdir(), 'cfab-system-'))
  if (!options.dir) TEMP_DIRS.push(dir)
  const statePath = join(dir, SETUP_STATE_FILE)
  if (options.recorded !== undefined) await writeFile(statePath, JSON.stringify({ setupVersion: options.recorded, at: RECORDED_AT }))
  if (options.stateText !== undefined) await writeFile(statePath, options.stateText)
  const fake = new FakeCli({ check: options.check, run: options.run, other: options.other })
  const progress: CliProgressPayload[] = []
  const order: string[] = []
  const changed: SystemInfo[] = []
  const invoker = new CliInvoker({
    getCfabDir: async () => options.cfabDir ?? '/tmp/u/store',
    onProgress: (payload) => progress.push(payload),
    spawn: fake.spawn
  })
  const cli = options.cli ?? { executable: BUNDLED, bundled: true }
  const service = new SetupService({
    userDataPath: dir,
    appVersion: '0.2.3',
    packaged: true,
    cli: invoker,
    getCliExecutable: () => cli,
    restartWatcher: async () => { order.push('restart') },
    broadcastReload: () => { order.push('reload') },
    onChanged: (info) => changed.push(info),
    isStoreOverridden: async () => {
      if (options.overridden === 'unreadable') throw new Error('settings.json could not be read')
      return options.overridden ?? false
    }
  })
  const stateText = async (): Promise<string | null> => readFile(statePath, 'utf-8').catch(() => null)
  const state = async (): Promise<Record<string, unknown> | null> => {
    const text = await stateText()
    return text === null ? null : (JSON.parse(text) as Record<string, unknown>)
  }
  return { dir, fake, invoker, service, progress, order, changed, statePath, state, stateText }
}

function parsedCheck(state: SetupCheck['state'], extra: Parameters<typeof checkAnswer>[1] = {}): SetupCheck {
  const check = parseSetupCheck(JSON.parse(checkAnswer(state, extra).stdout ?? '').data)
  assert.ok(check)
  return check
}

function setupChecks(): Definition[] {
  return [
    ['[R9-T1] a never-set-up account is set up automatically and the version recorded', async () => {
      const w = await world({ check: [checkAnswer('never_set_up'), checkAnswer('current')] })
      const info = await w.service.evaluateAtLaunch()
      const runs = w.fake.calls.filter((call) => kindOf(call.argv) === 'run')
      assert.equal(runs.length, 1)
      assert.deepEqual(runs[0].argv, ['setup'])
      assert.ok(!runs[0].argv.includes('--components'))
      const state = await w.state()
      assert.equal(state?.setupVersion, '0.2.3')
      assert.match(String(state?.at), /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/)
      assert.equal(info.setup.phase, 'current')
    }],
    ['[R9-T2] a run that created the store restarts the watcher and broadcasts the reload', async () => {
      const w = await world({ check: [checkAnswer('never_set_up'), checkAnswer('current')], run: [runAnswer('created')] })
      await w.service.evaluateAtLaunch()
      assert.deepEqual(w.order, ['restart', 'reload'])
    }],
    ['[R9-T3] a migrated or completed store also triggers the restart and reload', async () => {
      for (const store of ['migrated', 'completed']) {
        const w = await world({ check: [checkAnswer('never_set_up'), checkAnswer('current')], run: [runAnswer(store)] })
        await w.service.evaluateAtLaunch()
        assert.deepEqual(w.order, ['restart', 'reload'], store)
      }
    }],
    ['[R9-T4] a run that left the store unchanged does not restart the watcher', async () => {
      const w = await world({ check: [checkAnswer('never_set_up'), checkAnswer('current')], run: [runAnswer('unchanged')] })
      await w.service.evaluateAtLaunch()
      assert.deepEqual(w.order, [])
    }],
    ['[R9-T5] the check runs again after a successful run', async () => {
      const w = await world({ check: [checkAnswer('never_set_up'), checkAnswer('current')] })
      await w.service.evaluateAtLaunch()
      assert.equal(w.fake.count('check'), 2)
      const kinds = w.fake.log.filter((entry) => entry.startsWith('start:')).map((entry) => entry.split(':')[1])
      assert.deepEqual(kinds, ['check', 'run', 'check'])
    }],
    ['[R9-T6] a new package version with the check drifted runs setup and records the version', async () => {
      const w = await world({ recorded: '0.2.2', check: [checkAnswer('drifted')] })
      await w.service.evaluateAtLaunch()
      assert.equal(w.fake.count('run'), 1)
      assert.equal((await w.state())?.setupVersion, '0.2.3')
    }],
    ['[R9-T7] a new package version with the check current records the version without a run', async () => {
      const w = await world({ recorded: '0.2.2', check: [checkAnswer('current')] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(w.fake.count('run'), 0)
      assert.equal((await w.state())?.setupVersion, '0.2.3')
      assert.equal(info.setup.phase, 'current')
    }],
    ['[R9-T8] current with the version already recorded rewrites nothing', async () => {
      const w = await world({ recorded: '0.2.3', check: [checkAnswer('current')] })
      const before = await w.stateText()
      await w.service.evaluateAtLaunch()
      assert.equal(w.fake.count('run'), 0)
      assert.equal(await w.stateText(), before)
      assert.equal((await w.state())?.at, RECORDED_AT)
    }],
    ['[R9-T9] the same version with the check drifted does not run and shows drifted', async () => {
      const w = await world({ recorded: '0.2.3', check: [checkAnswer('drifted')] })
      const before = await w.stateText()
      const info = await w.service.evaluateAtLaunch()
      assert.equal(w.fake.count('run'), 0)
      assert.equal(info.setup.phase, 'drifted')
      assert.equal(await w.stateText(), before)
    }],
    ['[R9-T10] setup wanted while runs are in flight is held, with nothing run or recorded', async () => {
      const w = await world({ check: [checkAnswer('never_set_up', { inFlight: ['run-a', 'run-b'] })] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'held')
      assert.deepEqual(info.setup.inFlightRuns, ['run-a', 'run-b'])
      assert.equal(w.fake.count('run'), 0)
      assert.equal(await w.stateText(), null)
    }],
    ['[R9-T11] a new version with drift while runs are in flight is held', async () => {
      const w = await world({ recorded: '0.2.2', check: [checkAnswer('drifted', { inFlight: ['run-a'] })] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'held')
      assert.equal(w.fake.count('run'), 0)
      assert.equal((await w.state())?.setupVersion, '0.2.2')
    }],
    ['[R9-T12] in-flight runs do not hold a check that is already current', async () => {
      const w = await world({ recorded: '0.2.2', check: [checkAnswer('current', { inFlight: ['run-a'] })] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'current')
      assert.equal((await w.state())?.setupVersion, '0.2.3')
    }],
    ['[R9-T13] an unsupported store is blocked with its reason and never run', async () => {
      const w = await world({ check: [checkAnswer('never_set_up', { storeState: 'unsupported', storeReason: 'the store path is a plain file' })] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'blocked')
      assert.ok(info.setup.message?.includes('the store path is a plain file'), String(info.setup.message))
      assert.equal(w.fake.count('run'), 0)
    }],
    ['[R9-T14] an unsupported store is blocked even when the check says current', () => {
      const decision = decideSetup({
        check: { ok: true, check: parsedCheck('current', { storeState: 'unsupported', storeReason: 'unsupported layout' }) },
        bundled: true,
        appVersion: '0.2.3',
        recordedVersion: '0.2.3',
        storeOverridden: false
      })
      assert.equal(decision.phase, 'blocked')
      assert.equal(decision.run, false)
    }],
    ['[R9-T15] without a bundled CLI no state ever starts an automatic run', async () => {
      const cases: Array<[string, string | undefined, string]> = [['never_set_up', undefined, 'never_set_up'], ['drifted', '0.2.2', 'drifted'], ['current', undefined, 'current']]
      for (const [state, recorded, phase] of cases) {
        const w = await world({ cli: BARE, recorded, check: [checkAnswer(state)] })
        const info = await w.service.evaluateAtLaunch()
        assert.equal(w.fake.count('run'), 0, state)
        assert.equal(info.setup.phase, phase)
      }
    }],
    ['[R9-T16] a refused run is failed with its code, message and blockers, and nothing is recorded', async () => {
      const w = await world({
        check: [checkAnswer('never_set_up')],
        run: [errorAnswer('PRECONDITION_ERROR', 'migration refused', { blockers: [{ detail: 'a legacy server is running' }] })]
      })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'failed')
      assert.ok(info.setup.message?.includes('PRECONDITION_ERROR') && info.setup.message.includes('migration refused'), String(info.setup.message))
      assert.equal(info.setup.blockers.length, 1)
      assert.ok(info.setup.blockers[0].includes('a legacy server is running'))
      assert.equal(await w.stateText(), null)
    }],
    ['[R9-T17] after a failed run the next launch tries again', async () => {
      const first = await world({ check: [checkAnswer('never_set_up')], run: [errorAnswer('PRECONDITION_ERROR', 'migration refused')] })
      await first.service.evaluateAtLaunch()
      const second = await world({ dir: first.dir, check: [checkAnswer('never_set_up'), checkAnswer('current')] })
      await second.service.evaluateAtLaunch()
      assert.equal(second.fake.count('run'), 1)
      assert.equal((await second.state())?.setupVersion, '0.2.3')
    }],
    ['[R9-T18] a run that fails to spawn or times out is failed, not reported as success', async () => {
      for (const run of [{ reject: 'spawn cfab ENOENT' }, { timedOut: true, exitCode: -1 }]) {
        const w = await world({ check: [checkAnswer('never_set_up')], run: [run] })
        const info = await w.service.evaluateAtLaunch()
        assert.equal(info.setup.phase, 'failed')
        assert.equal(info.setup.lastRun?.ok, false)
        assert.equal(await w.stateText(), null)
      }
    }],
    ['[R9-T19] a check that fails to spawn gives phase unknown with no run', async () => {
      const w = await world({ check: [{ reject: 'spawn cfab ENOENT' }] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'unknown')
      assert.ok(info.setup.message?.includes('ENOENT'), String(info.setup.message))
      assert.equal(w.fake.count('run'), 0)
    }],
    ['[R9-T20] a check that times out gives phase unknown with no run', async () => {
      const w = await world({ check: [{ timedOut: true, exitCode: -1 }] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'unknown')
      assert.equal(w.fake.count('run'), 0)
    }],
    ['[R9-T21] unparseable check output gives phase unknown with no run', async () => {
      const w = await world({ check: [{ stdout: 'not json', exitCode: 0 }] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'unknown')
      assert.equal(w.fake.count('run'), 0)
    }],
    ['[R9-T22] an UNKNOWN_VERB answer gives phase unknown with no run', async () => {
      const w = await world({ check: [errorAnswer('UNKNOWN_VERB', 'no such verb: setup')] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'unknown')
      assert.ok(/UNKNOWN_VERB|no such verb/.test(info.setup.message ?? ''), String(info.setup.message))
      assert.equal(w.fake.count('run'), 0)
    }],
    ['[R9-T23] the check is bounded at 30 seconds and not queued', async () => {
      const held = gate()
      const w = await world({ check: [checkAnswer('current')], other: [{ stdout: runAnswer().stdout, gate: held.promise }] })
      const write = w.invoker.mutate('archive-epic', { slug: 'e1' })
      await w.service.recheck()
      const check = w.fake.calls.find((call) => kindOf(call.argv) === 'check')
      assert.equal(check?.options.timeoutMs, 30_000)
      assert.ok(!w.fake.log.includes('end:other:1'), 'the queued write had already finished')
      held.open()
      await write
    }],
    ['[R9-T24] setup calls carry the same CFAB_DIR as every other call', async () => {
      const w = await world({ cfabDir: '/tmp/u/store', check: [checkAnswer('never_set_up'), checkAnswer('current')] })
      await w.service.evaluateAtLaunch()
      const setupCalls = w.fake.calls.filter((call) => call.argv[0] === 'setup')
      assert.ok(setupCalls.length >= 2)
      for (const call of setupCalls) assert.equal(call.env.CFAB_DIR, '/tmp/u/store')
    }],
    ['[R9-T25] a manual run with runs in flight is refused without allowInFlight', async () => {
      const w = await world({ check: [checkAnswer('drifted', { inFlight: ['run-a'] })] })
      const result = await w.service.runSetup({ allowInFlight: false })
      assert.equal(result.ok, false)
      assert.deepEqual(result.refused?.inFlightRuns, ['run-a'])
      assert.equal(w.fake.count('run'), 0)
    }],
    ['[R9-T26] a manual run with runs in flight goes ahead with allowInFlight and records the version', async () => {
      const w = await world({ recorded: '0.2.2', check: [checkAnswer('drifted', { inFlight: ['run-a'] })] })
      const result = await w.service.runSetup({ allowInFlight: true })
      assert.equal(w.fake.count('run'), 1)
      assert.equal((await w.state())?.setupVersion, '0.2.3')
      assert.equal(result.info.setup.lastRun?.automatic, false)
    }],
    ['[R9-T27] the run goes through the mutation queue after a write already queued', async () => {
      const held = gate()
      const w = await world({ check: [checkAnswer('current')], other: [{ stdout: runAnswer().stdout, gate: held.promise }] })
      const write = w.invoker.mutate('archive-epic', { slug: 'e1' })
      const run = w.service.runSetup({ allowInFlight: true })
      await new Promise((resolve) => setTimeout(resolve, 30))
      assert.ok(!w.fake.log.some((entry) => entry.startsWith('start:run')), 'setup started while the write was running')
      held.open()
      await Promise.all([write, run])
      const log = w.fake.log
      assert.ok(log.indexOf('end:other:1') < log.findIndex((entry) => entry.startsWith('start:run')))
    }],
    ['[R9-T28] two setup runs requested together never overlap', async () => {
      const w = await world({ check: [checkAnswer('current')] })
      await Promise.all([w.service.runSetup({ allowInFlight: true }), w.service.runSetup({ allowInFlight: true })])
      const runs = w.fake.log.filter((entry) => entry.includes(':run:'))
      assert.equal(runs.length, 4)
      assert.ok(runs[0].startsWith('start') && runs[1].startsWith('end') && runs[2].startsWith('start') && runs[3].startsWith('end'), runs.join(' '))
    }],
    ['[R9-T29] the run has the 600 second long-running bound', async () => {
      const w = await world({ check: [checkAnswer('never_set_up'), checkAnswer('current')] })
      await w.service.evaluateAtLaunch()
      const run = w.fake.calls.find((call) => kindOf(call.argv) === 'run')
      assert.equal(run?.options.timeoutMs, 600_000)
    }],
    ['[R9-T30] the run emits a progress start and end naming the setup', async () => {
      const w = await world({ check: [checkAnswer('never_set_up'), checkAnswer('current')] })
      await w.service.evaluateAtLaunch()
      assert.deepEqual(w.progress.map((p) => p.phase), ['start', 'end'])
      assert.equal(w.progress[0].message, 'Setting up CFAB for this account')
      assert.equal(w.progress[0].opId, w.progress[1].opId)
    }],
    ['[R9-T31] a failing run still emits the progress end', async () => {
      const w = await world({ check: [checkAnswer('never_set_up')], run: [{ reject: 'spawn failed' }] })
      await w.service.evaluateAtLaunch()
      assert.deepEqual(w.progress.map((p) => p.phase), ['start', 'end'])
    }],
    ['[R9-T32] the phase is running while a run is in progress', async () => {
      const held = gate()
      const w = await world({ check: [checkAnswer('never_set_up'), checkAnswer('current')], run: [{ ...runAnswer(), gate: held.promise }] })
      const pending = w.service.evaluateAtLaunch()
      const started = await until(() => w.fake.log.some((entry) => entry.startsWith('start:run')))
      const phase = w.service.getInfo().setup.phase
      held.open()
      await pending
      assert.ok(started, 'the run never started')
      assert.equal(phase, 'running')
    }],
    ['[R9-T33] system:changed carries the new SystemInfo after every check and run', async () => {
      const w = await world({ check: [checkAnswer('never_set_up'), checkAnswer('current')] })
      await w.service.evaluateAtLaunch()
      const phases = w.changed.map((info) => info.setup.phase)
      assert.ok(phases.includes('running'), phases.join(' '))
      assert.ok(phases.indexOf('running') > 0, 'no event followed the first check')
      assert.equal(phases[phases.length - 1], 'current')
      assert.ok(w.changed.some((info) => info.setup.lastRun?.ok === true))
    }],
    ['[R9-T34] a missing setup-state.json counts as no recorded version', async () => {
      const w = await world({ check: [checkAnswer('drifted')] })
      await w.service.evaluateAtLaunch()
      assert.equal(w.fake.count('run'), 1)
    }],
    ['[R9-T35] a corrupt setup-state.json counts as no recorded version', async () => {
      for (const text of ['{not json', JSON.stringify({ setupVersion: 23 })]) {
        const w = await world({ stateText: text, check: [checkAnswer('drifted')] })
        await w.service.evaluateAtLaunch()
        assert.equal(w.fake.count('run'), 1, text)
      }
    }],
    ['[R9-T36] recording replaces the state file whole and leaves no temporary file', async () => {
      const w = await world({ stateText: JSON.stringify({ setupVersion: '0.2.2', at: RECORDED_AT, extra: 1 }), check: [checkAnswer('current')] })
      await w.service.evaluateAtLaunch()
      const state = await w.state()
      assert.deepEqual(Object.keys(state ?? {}).sort(), ['at', 'setupVersion'])
      assert.equal(state?.setupVersion, '0.2.3')
      assert.deepEqual(await readdir(w.dir), [SETUP_STATE_FILE])
    }],
    ['[R9-T37] the policy table: each row on the pure function', () => {
      const decide = (check: Parameters<typeof decideSetup>[0]['check'], bundled = true, recordedVersion: string | null = '0.2.3') =>
        decideSetup({ check, bundled, appVersion: '0.2.3', recordedVersion, storeOverridden: false })
      assert.deepEqual(decide({ ok: false, message: 'x' }), { phase: 'unknown', message: 'x', run: false, record: false })
      assert.equal(decide({ ok: true, check: parsedCheck('never_set_up') }, false).run, false)
      assert.equal(decide({ ok: true, check: parsedCheck('current') }, true, null).record, true)
      assert.equal(decide({ ok: true, check: parsedCheck('never_set_up') }).run, true)
      assert.equal(decide({ ok: true, check: parsedCheck('drifted') }, true, '0.2.2').run, true)
      assert.deepEqual(decide({ ok: true, check: parsedCheck('drifted') }), { phase: 'drifted', message: null, run: false, record: false })
    }],
    ['[R9-T38] a Settings store that needs migrating is not set up at launch, and Set up now still migrates it', async () => {
      const plain = checkAnswer('never_set_up', { storeState: 'plain', migrationNeeded: true })
      const w = await world({ overridden: true, check: [plain, plain, checkAnswer('current')], run: [runAnswer('migrated')] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'never_set_up')
      assert.equal(info.setup.message, OVERRIDE_NEEDS_MIGRATION)
      assert.equal(w.fake.count('run'), 0)
      assert.equal(await w.stateText(), null)
      const result = await w.service.runSetup()
      assert.equal(result.ok, true)
      assert.equal(w.fake.count('run'), 1)
      assert.equal(result.info.setup.phase, 'current')
    }],
    ['[R9-T39] a Settings store that needs no migration is still set up at launch', async () => {
      const w = await world({ overridden: true, check: [checkAnswer('never_set_up', { storeState: 'absent' }), checkAnswer('current')], run: [runAnswer('created')] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(w.fake.count('run'), 1)
      assert.equal(info.setup.phase, 'current')
    }],
    ['[R9-T40] the account\'s own plain store is still migrated at launch', async () => {
      const w = await world({ check: [checkAnswer('never_set_up', { storeState: 'plain', migrationNeeded: true }), checkAnswer('current')], run: [runAnswer('migrated')] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(w.fake.count('run'), 1)
      assert.equal(info.setup.phase, 'current')
    }],
    ['[R9-T41] unreadable settings count as an override, so a plain store is not migrated at launch', async () => {
      const w = await world({ overridden: 'unreadable', check: [checkAnswer('never_set_up', { storeState: 'plain', migrationNeeded: true })] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.setup.phase, 'never_set_up')
      assert.equal(w.fake.count('run'), 0)
    }]
  ]
}


function attentionInput(
  phase: AttentionInput['phase'],
  options: { origin?: string; missing?: Array<keyof AttentionInput['prerequisites']> } = {}
): AttentionInput {
  const prerequisites = JSON.parse(JSON.stringify(ALL_PRESENT)) as AttentionInput['prerequisites']
  for (const name of options.missing ?? []) prerequisites[name] = { present: false, path: null }
  return { phase, record: options.origin ? { origin: options.origin } : null, prerequisites }
}

function attentionChecks(): Definition[] {
  return [
    ['[R10-T1] each problem phase gives exactly one sentence', () => {
      const sentences = (['never_set_up', 'held', 'failed', 'blocked', 'unknown'] as const).map((phase) => {
        const result = computeAttention(attentionInput(phase))
        assert.equal(result.length, 1, phase)
        assert.ok(result[0].trim().length > 0, phase)
        return result[0]
      })
      assert.equal(new Set(sentences).size, 5)
    }],
    ['[R10-T2] a drift from a package-origin record gives a sentence', () => {
      assert.equal(computeAttention(attentionInput('drifted', { origin: 'package' })).length, 1)
    }],
    ['[R10-T3] a drift from a checkout-origin record gives none', () => {
      assert.deepEqual(computeAttention(attentionInput('drifted', { origin: 'checkout' })), [])
    }],
    ['[R10-T4] git missing gives a sentence naming git', () => {
      const result = computeAttention(attentionInput('current', { missing: ['git'] }))
      assert.equal(result.length, 1)
      assert.ok(result[0].includes('git'))
    }],
    ['[R10-T5] python3 missing gives a sentence naming python3', () => {
      const result = computeAttention(attentionInput('current', { missing: ['python3'] }))
      assert.equal(result.length, 1)
      assert.ok(result[0].includes('python3'))
    }],
    ['[R10-T6] all agent clients missing gives one sentence', () => {
      assert.equal(computeAttention(attentionInput('current', { missing: ['claude', 'codex', 'agy'] })).length, 1)
    }],
    ['[R10-T7] one or two agent clients missing gives none', () => {
      assert.deepEqual(computeAttention(attentionInput('current', { missing: ['claude'] })), [])
      assert.deepEqual(computeAttention(attentionInput('current', { missing: ['codex'] })), [])
      assert.deepEqual(computeAttention(attentionInput('current', { missing: ['agy'] })), [])
      assert.deepEqual(computeAttention(attentionInput('current', { missing: ['claude', 'codex'] })), [])
    }],
    ['[R10-T8] current with everything present gives an empty list', () => {
      assert.deepEqual(computeAttention(attentionInput('current')), [])
    }],
    ['[R10-T9] the in-progress phases give no sentence', () => {
      assert.deepEqual(computeAttention(attentionInput('checking')), [])
      assert.deepEqual(computeAttention(attentionInput('running')), [])
    }],
    ['[R10-T10] several problems give one sentence each', () => {
      assert.equal(computeAttention(attentionInput('never_set_up', { missing: ['git', 'python3'] })).length, 3)
    }],
    ['[R10-T11] computing attention does not change its input', () => {
      const input = attentionInput('failed', { missing: ['git'] })
      const copy = JSON.parse(JSON.stringify(input)) as AttentionInput
      const first = computeAttention(input)
      const second = computeAttention(input)
      assert.deepEqual(first, second)
      assert.deepEqual(input, copy)
    }],
    ['[R10-T12] the service fills attention from the check', async () => {
      const w = await world({ cli: BARE, check: [checkAnswer('never_set_up')] })
      const info = await w.service.evaluateAtLaunch()
      assert.equal(info.attention.length, 1)
    }]
  ]
}


const BUILD_FILE = `${RES}/build-info.json`
const BUILD = JSON.stringify({ version: '0.2.3', commit: '0123456789abcdef0123456789abcdef01234567', dirty: false, built_at: '2026-11-15T10:00:00Z' })
const files = (entries: Record<string, string>) => async (path: string): Promise<string | null> => entries[path] ?? null

interface FakeFs {
  executables: Set<string>
  real: Record<string, string>
  calls: string[]
  fs: { isExecutableFile: (path: string) => Promise<boolean>; realpath: (path: string) => Promise<string> }
}
function fakeFs(executables: string[], real: Record<string, string> = {}): FakeFs {
  const state = { executables: new Set(executables), real, calls: [] as string[] }
  return {
    ...state,
    fs: {
      isExecutableFile: async (path) => { state.calls.push(`exec ${path}`); return state.executables.has(path) },
      realpath: async (path) => { state.calls.push(`real ${path}`); return state.real[path] ?? path }
    }
  }
}
function versionQuery(answer: string | null) {
  const calls: Array<{ path: string; timeoutMs: number }> = []
  return { calls, query: async (path: string, timeoutMs: number) => { calls.push({ path, timeoutMs }); return answer } }
}
const BUNDLED_CLI = { executable: BUNDLED, bundled: true }
const PIPX_REAL = '/home/u/.local/pipx/venvs/cfab-cli/bin/cfab'

function sampleInfo(pathCli: SystemInfo['pathCli']): SystemInfo {
  return {
    product: { version: '0.2.3', packaged: true, commit: '0123456789abcdef0123456789abcdef01234567', builtAt: '2026-11-15T10:00:00Z' },
    cli: { executable: BUNDLED, bundled: true, version: '0.2.3' },
    pathCli,
    setup: {
      phase: 'current', message: null, storeState: 'branch', migrationNeeded: false, blockers: [], inFlightRuns: [], differences: [],
      record: { cliVersion: '0.2.3', deployedAt: '2026-11-15T10:05:00Z', origin: 'package', commit: '89abcde0' },
      lastRun: null
    },
    prerequisites: {
      claude: { present: true, path: '/usr/bin/claude' },
      codex: { present: false, path: null },
      agy: { present: true, path: '/usr/bin/agy' },
      git: { present: true, path: '/usr/bin/git' },
      python3: { present: true, path: '/usr/bin/python3' }
    },
    attention: []
  }
}

function aboutChecks(): Definition[] {
  return [
    ['[R11-T1] a packaged app with the build file reports its version, commit and build date', async () => {
      assert.deepEqual(await readBuildInfo({ packaged: true, appVersion: '0.2.3', resourcesPath: RES, readText: files({ [BUILD_FILE]: BUILD }) }),
        { version: '0.2.3', packaged: true, commit: '0123456789abcdef0123456789abcdef01234567', builtAt: '2026-11-15T10:00:00Z' })
    }],
    ['[R11-T2] a packaged app\'s version comes from the app, not the file', async () => {
      const info = await readBuildInfo({ packaged: true, appVersion: '0.2.3', resourcesPath: RES,
        readText: files({ [BUILD_FILE]: JSON.stringify({ ...JSON.parse(BUILD), version: '0.2.2' }) }) })
      assert.equal(info.version, '0.2.3')
    }],
    ['[R11-T3] a missing build file gives no commit and no date', async () => {
      assert.deepEqual(await readBuildInfo({ packaged: true, appVersion: '0.2.3', resourcesPath: RES, readText: files({}) }),
        { version: '0.2.3', packaged: true, commit: null, builtAt: null })
    }],
    ['[R11-T4] a malformed build file gives no commit and no date', async () => {
      for (const text of ['{', '["x"]', JSON.stringify({ version: '0.2.3', commit: 7 })]) {
        const info = await readBuildInfo({ packaged: true, appVersion: '0.2.3', resourcesPath: RES, readText: files({ [BUILD_FILE]: text }) })
        assert.equal(info.commit, null, text)
        assert.equal(info.builtAt, null, text)
        assert.equal(info.version, '0.2.3')
      }
    }],
    ['[R11-T5] an app that is not packaged reports dev with no commit or date', async () => {
      assert.deepEqual(await readBuildInfo({ packaged: false, appVersion: '0.0.0-dev', resourcesPath: RES, readText: files({ [BUILD_FILE]: BUILD }) }),
        { version: 'dev', packaged: false, commit: null, builtAt: null })
    }],
    ['[R11-T6] the CLI version is parsed from the --version line', () => {
      assert.equal(parseCliVersion('cfab, version 0.2.3\n'), '0.2.3')
      assert.equal(parseCliVersion('cfab, version 0.0.0.dev0'), '0.0.0.dev0')
    }],
    ['[R11-T7] other output gives no version', () => {
      for (const text of ['', 'Usage: cfab [OPTIONS] COMMAND', 'cfab version 0.2.3', 'other, version 1.0']) {
        assert.equal(parseCliVersion(text), null, text)
      }
    }],
    ['[R11-T8] no cfab on the inherited PATH gives nothing to flag', async () => {
      const disk = fakeFs([])
      const query = versionQuery('0.1.0')
      assert.equal(await findPathCli({ cli: BUNDLED_CLI, pathEnv: '/a:/b', fs: disk.fs, queryVersion: query.query }), null)
      assert.equal(query.calls.length, 0)
    }],
    ['[R11-T9] the PATH cfab resolving to the bundled executable gives nothing to flag', async () => {
      const disk = fakeFs(['/usr/bin/cfab'], { '/usr/bin/cfab': BUNDLED })
      const query = versionQuery('0.1.0')
      assert.equal(await findPathCli({ cli: BUNDLED_CLI, pathEnv: '/usr/local/bin:/usr/bin', fs: disk.fs, queryVersion: query.query }), null)
      assert.equal(query.calls.length, 0)
    }],
    ['[R11-T10] another cfab with a different version is flagged with its path and version', async () => {
      const disk = fakeFs(['/home/u/.local/bin/cfab'], { '/home/u/.local/bin/cfab': PIPX_REAL })
      const query = versionQuery('0.1.0')
      const pathCli = await findPathCli({ cli: BUNDLED_CLI, pathEnv: '/home/u/.local/bin:/usr/bin', fs: disk.fs, queryVersion: query.query })
      assert.deepEqual(pathCli, { path: '/home/u/.local/bin/cfab', version: '0.1.0' })
      assert.equal(isPathCliFlagged(pathCli, '0.2.3'), true)
    }],
    ['[R11-T11] another cfab that gives no version is flagged with version null', async () => {
      const disk = fakeFs(['/home/u/.local/bin/cfab'], { '/home/u/.local/bin/cfab': PIPX_REAL })
      const query = versionQuery(null)
      const pathCli = await findPathCli({ cli: BUNDLED_CLI, pathEnv: '/home/u/.local/bin:/usr/bin', fs: disk.fs, queryVersion: query.query })
      assert.deepEqual(pathCli, { path: '/home/u/.local/bin/cfab', version: null })
      assert.equal(isPathCliFlagged(pathCli, '0.2.3'), true)
    }],
    ['[R11-T12] another cfab with the same version is not flagged', async () => {
      const disk = fakeFs(['/home/u/.local/bin/cfab'], { '/home/u/.local/bin/cfab': PIPX_REAL })
      const query = versionQuery('0.2.3')
      const pathCli = await findPathCli({ cli: BUNDLED_CLI, pathEnv: '/home/u/.local/bin:/usr/bin', fs: disk.fs, queryVersion: query.query })
      assert.equal(isPathCliFlagged(pathCli, '0.2.3'), false)
    }],
    ['[R11-T13] the other cfab is asked for its version with a 5 second bound', async () => {
      const disk = fakeFs(['/home/u/.local/bin/cfab'], { '/home/u/.local/bin/cfab': PIPX_REAL })
      const query = versionQuery('0.1.0')
      await findPathCli({ cli: BUNDLED_CLI, pathEnv: '/home/u/.local/bin:/usr/bin', fs: disk.fs, queryVersion: query.query })
      assert.deepEqual(query.calls, [{ path: '/home/u/.local/bin/cfab', timeoutMs: 5000 }])
    }],
    ['[R11-T14] only the first executable cfab on PATH is taken', async () => {
      const disk = fakeFs(['/c/cfab'])
      const query = versionQuery('0.1.0')
      const pathCli = await findPathCli({ cli: BUNDLED_CLI, pathEnv: '/a:/b:/c', fs: disk.fs, queryVersion: query.query })
      assert.equal(pathCli?.path, '/c/cfab')
    }],
    ['[R11-T15] without a bundled CLI the PATH is not walked', async () => {
      const disk = fakeFs(['/usr/bin/cfab'])
      const query = versionQuery('0.1.0')
      assert.equal(await findPathCli({ cli: BARE, pathEnv: '/usr/bin', fs: disk.fs, queryVersion: query.query }), null)
      assert.deepEqual(disk.calls, [])
      assert.equal(query.calls.length, 0)
    }],
    ['[R11-T16] a flagged PATH cfab does not count as attention', async () => {
      const w = await world({ recorded: '0.2.3', check: [checkAnswer('current')] })
      const disk = fakeFs(['/home/u/.local/bin/cfab'], { '/home/u/.local/bin/cfab': PIPX_REAL })
      const query = versionQuery('0.1.0')
      const service = new SetupService({
        userDataPath: w.dir, appVersion: '0.2.3', packaged: true, cli: w.invoker,
        getCliExecutable: () => BUNDLED_CLI, restartWatcher: async () => {}, broadcastReload: () => {},
        queryCliVersion: async () => '0.2.3',
        findPathCli: (cli) => findPathCli({ cli, pathEnv: '/home/u/.local/bin:/usr/bin', fs: disk.fs, queryVersion: query.query })
      })
      await service.evaluateAtLaunch()
      const info = service.getInfo()
      assert.deepEqual(info.pathCli, { path: '/home/u/.local/bin/cfab', version: '0.1.0' })
      assert.deepEqual(info.attention, [])
    }],
    ['[R11-T17] the copied text holds every About row, the setup phase with its record, and the four prerequisites', () => {
      const text = buildAboutCopyText(sampleInfo(null))
      for (const part of ['0.2.3', '0123456789abcdef0123456789abcdef01234567', '2026-11-15T10:00:00Z', 'bundled', 'current', 'package',
        '89abcde0', '2026-11-15T10:05:00Z']) {
        assert.ok(text.includes(part), part)
      }
      const lines = text.split('\n')
      for (const [label, expected] of [['Claude Code', '/usr/bin/claude'], ['git', '/usr/bin/git'], ['python3', '/usr/bin/python3'], ['Codex', 'missing']]) {
        assert.ok(lines.some((line) => line.startsWith(label) && line.includes(expected)), `${label}: ${expected}`)
      }
      assert.ok(!/[<>]/.test(text))
    }],
    ['[R11-T18] the copied text includes the flagged line only when the PATH cfab is flagged', () => {
      const flagged = buildAboutCopyText(sampleInfo({ path: '/home/u/.local/bin/cfab', version: '0.1.0' }))
      assert.ok(flagged.includes('/home/u/.local/bin/cfab') && flagged.includes('0.1.0'))
      assert.ok(!buildAboutCopyText(sampleInfo(null)).includes('/home/u/.local/bin/cfab'))
    }],
    ['[R11-T19] without a successful check, a failed or running setup reports its prerequisites not checked, in About and in Copy', () => {
      for (const phase of ['failed', 'running', 'unknown'] as const) {
        const base = sampleInfo(null)
        const info: SystemInfo = { ...base, setup: { ...base.setup, phase, storeState: null, record: null },
          prerequisites: { claude: { present: false, path: null }, codex: { present: false, path: null }, agy: { present: false, path: null }, git: { present: false, path: null }, python3: { present: false, path: null } } }
        assert.equal(prerequisitesChecked(info), false, phase)
        const lines = buildAboutCopyText(info).split('\n')
        for (const label of ['Claude Code', 'Codex', 'Antigravity (agy)', 'git', 'python3']) {
          assert.ok(lines.some((line) => line === `${label}: not checked`), `${phase} ${label}`)
        }
      }
      assert.equal(prerequisitesChecked(sampleInfo(null)), true)
    }],
    ['[R11-T20] the service fills the product and CLI details', async () => {
      const w = await world({ recorded: '0.2.3', check: [checkAnswer('current')] })
      const service = new SetupService({
        userDataPath: w.dir, appVersion: '0.2.3', packaged: true, cli: w.invoker,
        getCliExecutable: () => BUNDLED_CLI, restartWatcher: async () => {}, broadcastReload: () => {},
        readBuildInfo: () => readBuildInfo({ packaged: true, appVersion: '0.2.3', resourcesPath: RES, readText: files({ [BUILD_FILE]: BUILD }) }),
        queryCliVersion: async () => '0.2.3'
      })
      const info = await service.evaluateAtLaunch()
      assert.equal(info.product.commit, '0123456789abcdef0123456789abcdef01234567')
      assert.equal(info.cli.version, '0.2.3')
      assert.equal(info.pathCli, null)
    }]
  ]
}

type IndexStateModule = typeof import('../src/shared/projectIndexState')

async function indexState(): Promise<IndexStateModule> {
  return import('../src/shared/projectIndexState')
}

async function hintStrings(): Promise<string[]> {
  const mod = (await indexState()) as unknown as Record<string, unknown>
  return Object.entries(mod)
    .filter(([name, value]) => name.endsWith('_HINT') && typeof value === 'string')
    .map(([, value]) => value as string)
}

const EMPTY_STATE_SOURCES = [
  'src/renderer/knowledge/KnowledgeNavigator.tsx',
  'src/renderer/code/CodeNavigator.tsx',
  'src/renderer/knowledge/KnowledgeBoard.tsx',
  'src/renderer/knowledge/tabs/OverviewTab.tsx',
  'src/renderer/knowledge/tabs/TechStackTab.tsx'
]
const OLD_WORDINGS = ['cfab index update-codemap', 'cfab index command', 'cfab CLI', 'cfab-index command']

function indexHintChecks(): Definition[] {
  return [
    ['[R12-T1] the three hint texts are the agreed ones', async () => {
      const hints = await hintStrings()
      for (const expected of [
        "Run /cfab-index in a Claude Code session started in the project's repository.",
        "Run /cfab-index in a Claude Code session started in a project's repository to see it here.",
        "The initial index writes it: run /cfab-index in a Claude Code session started in the project's repository."
      ]) assert.ok(hints.includes(expected), expected)
    }],
    ['[R12-T2] every hint names /cfab-index and none carries an old wording', async () => {
      const hints = await hintStrings()
      assert.ok(hints.length >= 3)
      for (const hint of hints) {
        assert.ok(hint.includes('/cfab-index'), hint)
        for (const old of OLD_WORDINGS) assert.ok(!hint.includes(old), `${hint} holds ${old}`)
      }
    }],
    ['[R12-T3] the five empty states hold no old hint and use the shared strings', async () => {
      for (const rel of EMPTY_STATE_SOURCES) {
        const text = await readFile(join(DESKTOP_ROOT, rel), 'utf8')
        for (const old of [
          'Index a project using the cfab index command.',
          'Index a project with the cfab CLI to see it here.',
          'Run cfab index update-codemap to generate one.'
        ]) assert.ok(!text.includes(old), `${rel} holds ${old}`)
        assert.match(text, /from '(?:\.\.\/)+shared\/projectIndexState'/, rel)
      }
    }],
    ['[R12-T4] the EmptyState comments name no cfab-index command', async () => {
      const text = await readFile(join(DESKTOP_ROOT, 'src/renderer/components/shared/EmptyState.tsx'), 'utf8')
      for (const old of ['cfab index command', 'cfab-index command', 'cfab CLI']) {
        assert.ok(!text.includes(old), old)
      }
    }]
  ]
}

type KnowledgeLoader = typeof import('../src/main/store/loaders/knowledge')
type StalenessSource = import('../src/main/store/loaders/knowledge').ContextStalenessSource

async function knowledgeLoader(): Promise<KnowledgeLoader> {
  return import('../src/main/store/loaders/knowledge')
}

async function registryStore(status: string): Promise<string> {
  const dir = await mkdtemp(join(tmpdir(), 'index-state-'))
  TEMP_DIRS.push(dir)
  await mkdir(join(dir, 'knowledge', 'projects', 'demo'), { recursive: true })
  await writeFile(join(dir, 'knowledge', 'projects.json'), JSON.stringify({
    projects: [{
      id: 'demo', display_name: 'demo', path: 'demo', branch: 'main', status,
      git_commit: status === 'complete' ? 'a'.repeat(40) : null, indexed_at: null
    }]
  }))
  return dir
}

function stalenessSource(
  freshness: { status: string; commits_behind?: number | null } | { fail: string },
  calls: string[] = []
): StalenessSource {
  return {
    async getContextStatus() {
      calls.push('status')
      if ('fail' in freshness) return { ok: false, message: freshness.fail } as never
      return {
        ok: true,
        data: {
          knowledge: {
            projects: [{
              project_id: 'demo', path: 'demo', branch: 'main', exists: true, indexed_commit: 'a'.repeat(40),
              current_commit: 'b'.repeat(40), commits_behind: freshness.commits_behind ?? 0, status: freshness.status
            }],
            total_projects: 1
          }
        }
      } as never
    },
    async getContextOverviewStaleness() {
      calls.push('overview')
      return { ok: true, data: { systems: [] } } as never
    }
  }
}

const NOT_INDEXED_STATUSES = ['pending', 'in_progress', 'failed']

function notIndexedChecks(): Definition[] {
  return [
    ['[R13-T1] isNotIndexed is true for the three not-indexed statuses', async () => {
      const { isNotIndexed } = await indexState()
      for (const status of NOT_INDEXED_STATUSES) assert.equal(isNotIndexed(status), true, status)
    }],
    ['[R13-T2] isNotIndexed is false for complete, other text and a missing value', async () => {
      const { isNotIndexed } = await indexState()
      for (const status of ['complete', 'archived-ish', '', undefined, null]) {
        assert.equal(isNotIndexed(status), false, String(status))
      }
    }],
    ['[R13-T3] projectStatusDisplay gives each row of the table', async () => {
      const { projectStatusDisplay } = await indexState()
      const complete = projectStatusDisplay('complete')
      assert.deepEqual([complete.label, complete.tone], ['complete', 'success'])
      for (const [status, label, tone] of [
        ['pending', 'not indexed', 'neutral'],
        ['in_progress', 'index in progress', 'active'],
        ['failed', 'index failed', 'error']
      ] as const) {
        const display = projectStatusDisplay(status)
        assert.deepEqual([display.label, display.tone], [label, tone], status)
        assert.ok(display.tooltip?.includes('/cfab-index'), status)
      }
    }],
    ['[R13-T4] an unknown status keeps its text with the neutral tone', async () => {
      const { projectStatusDisplay } = await indexState()
      const display = projectStatusDisplay('archived-ish')
      assert.deepEqual([display.label, display.tone], ['archived-ish', 'neutral'])
    }],
    ['[R13-T5] offersUpdate is never true for a project that is not indexed', async () => {
      const { offersUpdate } = await indexState()
      for (const status of NOT_INDEXED_STATUSES) {
        for (const staleness of ['stale', 'up_to_date', 'unknown', 'not_indexed'] as const) {
          for (const busy of [true, false]) assert.equal(offersUpdate(status, staleness, busy), false, `${status} ${staleness} ${busy}`)
        }
      }
    }],
    ['[R13-T6] offersUpdate for a complete project keeps the rule of stale or busy', async () => {
      const { offersUpdate } = await indexState()
      assert.equal(offersUpdate('complete', 'stale', false), true)
      assert.equal(offersUpdate('complete', 'up_to_date', true), true)
      assert.equal(offersUpdate('complete', 'up_to_date', false), false)
    }],
    ['[R13-T7] indexLaunchArgs carries the index launch and the directory when it exists', async () => {
      const { indexLaunchArgs } = await indexState()
      const dir = join(tmpdir(), 'index-state-demo')
      const args = indexLaunchArgs('demo', dir, true)
      assert.equal(args.agentType, 'index')
      assert.deepEqual(args.attachment, { type: 'project', ref: 'demo' })
      assert.deepEqual(args.intent, { kind: 'workflow', workflow: 'index', taskSuffix: ' demo' })
      assert.equal(args.cwd, dir)
    }],
    ['[R13-T8] indexLaunchArgs leaves cwd out when the directory is missing or unresolved', async () => {
      const { indexLaunchArgs } = await indexState()
      for (const args of [indexLaunchArgs('demo', join(tmpdir(), 'gone'), false), indexLaunchArgs('demo', null, true)]) {
        assert.ok(!('cwd' in args))
        assert.equal(args.agentType, 'index')
        assert.equal(args.intent.taskSuffix, ' demo')
      }
    }],
    ['[R13-T9] only the Index launch carries a directory, through indexLaunchArgs', async () => {
      for (const rel of ['KnowledgeBoard.tsx', 'ProjectOverview.tsx', 'ProjectRow.tsx']) {
        const text = await readFile(join(DESKTOP_ROOT, 'src/renderer/knowledge', rel), 'utf8')
        assert.ok(!/\bcwd\s*:/.test(text) && !/\bcwd\s*=/.test(text), rel)
        if (rel !== 'KnowledgeBoard.tsx') assert.match(text, /indexLaunchArgs\(/, rel)
      }
    }],
    ['[R13-T10] getStaleness answers not_indexed from the registry with no CLI call', async () => {
      const { getStaleness } = await knowledgeLoader()
      for (const status of NOT_INDEXED_STATUSES) {
        const calls: string[] = []
        const result = await getStaleness(await registryStore(status), 'demo', stalenessSource({ status: 'behind' }, calls))
        assert.ok(result, status)
        assert.equal(result.status, 'not_indexed', status)
        assert.equal(result.error, null)
        assert.deepEqual([result.commits_behind, result.current_head, result.indexed_commit], [null, null, null])
        assert.deepEqual(result.systems, [])
        assert.equal(result.stale_system_count, 0)
        assert.deepEqual(calls, [], status)
      }
    }],
    ['[R13-T11] a not-indexed project with no CLI source still answers not_indexed', async () => {
      const { getStaleness } = await knowledgeLoader()
      const result = await getStaleness(await registryStore('pending'), 'demo')
      assert.equal(result?.status, 'not_indexed')
      assert.equal(result?.error, null)
    }],
    ['[R13-T12] a complete project whose CLI freshness is not-indexed maps to not_indexed', async () => {
      const { getStaleness } = await knowledgeLoader()
      const result = await getStaleness(await registryStore('complete'), 'demo', stalenessSource({ status: 'not-indexed' }))
      assert.equal(result?.status, 'not_indexed')
    }],
    ['[R13-T13] a complete project keeps its staleness', async () => {
      const { getStaleness } = await knowledgeLoader()
      const store = await registryStore('complete')
      const behind = await getStaleness(store, 'demo', stalenessSource({ status: 'behind', commits_behind: 3 }))
      assert.deepEqual([behind?.status, behind?.commits_behind], ['stale', 3])
      const current = await getStaleness(store, 'demo', stalenessSource({ status: 'up-to-date' }))
      assert.equal(current?.status, 'up_to_date')
    }],
    ['[R13-T14] a failed CLI call on a complete project still degrades to unknown', async () => {
      const { getStaleness } = await knowledgeLoader()
      const result = await getStaleness(await registryStore('complete'), 'demo', stalenessSource({ fail: 'spawn failed' }))
      assert.equal(result?.status, 'unknown')
      assert.ok(result?.error?.includes('spawn failed'))
    }]
  ]
}

async function main(): Promise<void> {
  const checks = await runChecks([
    ...cliPathChecks(), ...setupChecks(), ...attentionChecks(), ...aboutChecks(), ...indexHintChecks(), ...notIndexedChecks(), ...usageChecks()
  ])
  await Promise.all(TEMP_DIRS.map((dir) => rm(dir, { recursive: true, force: true })))
  for (const check of checks) {
    console.log(`[${check.pass ? 'PASS' : 'FAIL'}] ${check.id} -- ${check.description}`)
    if (check.detail) console.log(`       ${check.detail}`)
  }
  const passed = checks.filter((check) => check.pass).length
  console.log(JSON.stringify({ harness: 'system', passed, total: checks.length }))
  if (passed !== checks.length) process.exitCode = 1
}

main().catch((error: unknown) => {
  console.error('system harness crashed:', error instanceof Error ? error.message : String(error))
  process.exitCode = 1
})
