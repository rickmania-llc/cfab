// Account setup from the app: checks after launch, runs setup when the policy wants it, and reports a SystemInfo.
// Electron-dependent values come in as constructor arguments, so the system harness runs it under plain Node.

import { readFile, rename, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import type { CliResult } from '../../shared/types/cli'
import type {
  PrerequisiteName,
  Prerequisite,
  RunSetupOptions,
  RunSetupResult,
  SetupPhase,
  SystemInfo
} from '../../shared/types/system'
import type { DataResult } from '../cli/envelope'
import type { CliExecutable } from '../cli/cliPath'
import { computeAttention } from './attention'
import { decideSetup, describeItem, parseSetupCheck, PREREQUISITE_NAMES, type CheckOutcome, type SetupCheck } from './setupPolicy'

export const SETUP_STATE_FILE = 'setup-state.json'
const STORE_CHANGED = new Set(['created', 'migrated', 'completed'])

export interface SetupCli {
  setupCheck(): Promise<DataResult<unknown>>
  runSetup(): Promise<CliResult>
}

export interface SetupServiceDeps {
  userDataPath: string
  appVersion: string
  packaged: boolean
  cli: SetupCli
  getCliExecutable: () => CliExecutable
  /** Restarts the watch tree, so a store that setup just created is watched. */
  restartWatcher: () => Promise<void>
  /** Tells every window to re-read the store from scratch. */
  broadcastReload: () => void
  onChanged?: (info: SystemInfo) => void
  now?: () => Date
  /** The product's commit and build date; without it they stay null. */
  readBuildInfo?: () => Promise<SystemInfo['product']>
  /** The version of the CLI this app runs. */
  queryCliVersion?: () => Promise<string | null>
  /** The `cfab` a terminal would run, when it is not the app's own. */
  findPathCli?: (cli: CliExecutable) => Promise<SystemInfo['pathCli']>
  /** Whether Settings names the store; without it the store is the account's own. */
  isStoreOverridden?: () => Promise<boolean>
}

const missingPrerequisites = (): Record<PrerequisiteName, Prerequisite> =>
  Object.fromEntries(PREREQUISITE_NAMES.map((name) => [name, { present: false, path: null }])) as Record<
    PrerequisiteName,
    Prerequisite
  >

const presentPrerequisites = (): Record<PrerequisiteName, Prerequisite> =>
  Object.fromEntries(PREREQUISITE_NAMES.map((name) => [name, { present: true, path: null }])) as Record<
    PrerequisiteName,
    Prerequisite
  >

export class SetupService {
  private readonly deps: SetupServiceDeps
  private readonly statePath: string
  private phase: SetupPhase = 'checking'
  private message: string | null = null
  private check: SetupCheck | null = null
  private blockers: string[] = []
  private lastRun: SystemInfo['setup']['lastRun'] = null
  private writeSeq = 0
  private product: SystemInfo['product'] | null = null
  private cliVersion: string | null = null
  private pathCli: SystemInfo['pathCli'] = null

  constructor(deps: SetupServiceDeps) {
    this.deps = deps
    this.statePath = join(deps.userDataPath, SETUP_STATE_FILE)
  }

  getInfo(): SystemInfo {
    const cli = this.deps.getCliExecutable()
    const record = this.check?.record ?? null
    const prerequisites = this.check?.prerequisites ?? missingPrerequisites()
    return {
      product: this.product ?? {
        version: this.deps.packaged ? this.deps.appVersion : 'dev',
        packaged: this.deps.packaged,
        commit: null,
        builtAt: null
      },
      cli: { executable: cli.executable, bundled: cli.bundled, version: this.cliVersion },
      pathCli: this.pathCli,
      setup: {
        phase: this.phase,
        message: this.message,
        storeState: this.check?.storeState ?? null,
        migrationNeeded: this.check?.migrationNeeded ?? false,
        blockers: this.blockers.length > 0 ? [...this.blockers] : [...(this.check?.blockers ?? [])],
        inFlightRuns: [...(this.check?.inFlightRuns ?? [])],
        differences: [...(this.check?.differences ?? [])],
        record,
        lastRun: this.lastRun
      },
      prerequisites,
      // Without a check the prerequisites are unknown, not missing.
      attention: computeAttention({ phase: this.phase, record, prerequisites: this.check?.prerequisites ?? presentPrerequisites() })
    }
  }

  /** The launch evaluation: check, then run setup when the policy wants it. */
  async evaluateAtLaunch(): Promise<SystemInfo> {
    await this.loadDetails()
    const decision = await this.checkAndDecide(true)
    if (decision.run) await this.runOnce(true)
    return this.getInfo()
  }

  /** A check on request; it never starts setup by itself. */
  async recheck(): Promise<SystemInfo> {
    await this.loadDetails()
    await this.checkAndDecide(false)
    return this.getInfo()
  }

  /** A person's run. Refused while factory runs are in flight unless `allowInFlight` is given. */
  async runSetup(options: RunSetupOptions = {}): Promise<RunSetupResult> {
    await this.checkAndDecide(false)
    const inFlight = this.check?.inFlightRuns ?? []
    if (inFlight.length > 0 && !options.allowInFlight) {
      return { ok: false, refused: { inFlightRuns: [...inFlight] }, info: this.getInfo() }
    }
    const ok = await this.runOnce(false)
    return { ok, info: this.getInfo() }
  }

  /** None of these may fail the evaluation; each falls back to "unknown". */
  private async loadDetails(): Promise<void> {
    const { readBuildInfo, queryCliVersion, findPathCli } = this.deps
    if (readBuildInfo) this.product = await readBuildInfo().catch(() => this.product)
    if (queryCliVersion) this.cliVersion = await queryCliVersion().catch(() => null)
    if (findPathCli) this.pathCli = await findPathCli(this.deps.getCliExecutable()).catch(() => null)
  }

  private async checkAndDecide(allowRun: boolean): Promise<{ run: boolean }> {
    this.setPhase('checking', null)
    const outcome = await this.runCheck()
    this.check = outcome.ok ? outcome.check : null
    this.blockers = []
    const recordedVersion = await this.readRecordedVersion()
    // Unreadable settings count as an override, so a failed read never leads to an unasked migration.
    const storeOverridden = (await this.deps.isStoreOverridden?.().catch(() => true)) ?? false
    const decision = decideSetup({
      check: outcome,
      bundled: this.deps.getCliExecutable().bundled,
      appVersion: this.deps.appVersion,
      recordedVersion,
      storeOverridden
    })
    if (decision.record) await this.recordVersion()
    const run = allowRun && decision.run
    // Outside the launch evaluation a wanted run is shown as the state the check found.
    const phase = decision.run && !run && outcome.ok ? outcome.check.state : decision.phase
    this.setPhase(run ? 'running' : phase, decision.message)
    return { run }
  }

  private async runCheck(): Promise<CheckOutcome> {
    let result: DataResult<unknown>
    try {
      result = await this.deps.cli.setupCheck()
    } catch (error) {
      return { ok: false, message: `setup --check could not run: ${errorText(error)}` }
    }
    if (!result.ok) return { ok: false, message: `${result.code ?? 'ERROR'}: ${result.message ?? 'setup --check failed'}` }
    const check = parseSetupCheck(result.data)
    return check ? { ok: true, check } : { ok: false, message: 'setup --check answered in a form this app does not understand' }
  }

  private async runOnce(automatic: boolean): Promise<boolean> {
    this.setPhase('running', null)
    let result: CliResult
    try {
      result = await this.deps.cli.runSetup()
    } catch (error) {
      result = { ok: false, verb: 'setup', code: 'IO_ERROR', message: `setup could not run: ${errorText(error)}` }
    }
    const at = this.now()
    if (!result.ok) {
      const message = `${result.code ?? 'ERROR'}: ${result.message ?? 'setup failed'}`
      const blockers = result.details?.blockers
      this.lastRun = { at, automatic, ok: false, written: 0, removed: 0, message }
      this.blockers = Array.isArray(blockers) ? blockers.map(describeItem) : []
      this.setPhase('failed', message)
      return false
    }
    await this.recordVersion()
    this.lastRun = {
      at,
      automatic,
      ok: true,
      written: numberOr(result.extra?.written),
      removed: numberOr(result.extra?.removed),
      message: null
    }
    if (STORE_CHANGED.has(result.statuses?.store ?? '')) {
      await this.deps.restartWatcher().catch(() => {})
      this.deps.broadcastReload()
    }
    await this.checkAndDecide(false)
    return true
  }

  private async readRecordedVersion(): Promise<string | null> {
    try {
      const parsed: unknown = JSON.parse(await readFile(this.statePath, 'utf-8'))
      const version = (parsed as { setupVersion?: unknown } | null)?.setupVersion
      return typeof version === 'string' ? version : null
    } catch {
      return null
    }
  }

  private async recordVersion(): Promise<void> {
    const body = JSON.stringify({ setupVersion: this.deps.appVersion, at: this.now() }, null, 2)
    const tmp = `${this.statePath}.${process.pid}.${(this.writeSeq += 1)}.tmp`
    try {
      await writeFile(tmp, body, 'utf-8')
      await rename(tmp, this.statePath)
    } catch {
      // An unwritable state file only means the next launch checks again.
    }
  }

  private setPhase(phase: SetupPhase, message: string | null): void {
    this.phase = phase
    this.message = message
    this.emit()
  }

  private emit(): void {
    this.deps.onChanged?.(this.getInfo())
  }

  private now(): string {
    return (this.deps.now?.() ?? new Date()).toISOString().replace(/\.\d{3}Z$/, 'Z')
  }
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function numberOr(value: unknown): number {
  return typeof value === 'number' ? value : 0
}
