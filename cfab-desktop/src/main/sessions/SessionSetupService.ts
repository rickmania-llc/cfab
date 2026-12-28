// The state of the Sessions switch, read from and changed through `cfab sessions`.
import { shortPath } from '../../shared/bots/botText'
import { asObject, asString } from '../../shared/guards'
import type { SessionSetup, SessionSetupAnswer, SessionSetupApi, StartupLineState } from '../../shared/ipc'
import type { CliResult } from '../../shared/types/cli'
import type { CliInvoker } from '../cli/CliInvoker'

export interface SessionSetupDeps {
  cli: Pick<CliInvoker, 'sessionsConfig' | 'changeSessions'>
  /** The store that Settings names, or null for the usual one. */
  namedStore: () => Promise<string | null>
  home: string
  /** Runs after a change, because other parts of the app tell of the same state. */
  onChanged?: () => void
}

const LINE_STATES: readonly StartupLineState[] = ['present', 'missing', 'changed', 'damaged', 'no_line_for_shell']
const UNREADABLE = 'cfab gave an answer that this app cannot read.'

const strings = (value: unknown): string[] | null =>
  Array.isArray(value) && value.every((each) => typeof each === 'string') ? (value as string[]) : null

/** `cfab sessions config --json`, or null when it does not say all that the section needs. */
function setupOf(said: Record<string, unknown> | undefined, home: string): SessionSetup | null {
  const line = asObject(said?.startup_line)
  const state = LINE_STATES.find((each) => each === line?.state)
  const leaveKey = asString(said?.leave_key)
  if (!said || !line || !state || !leaveKey || typeof said.set_up !== 'boolean') return null
  const file = asString(line.file)
  return {
    helper: said.helper === 'off' ? 'off' : 'on',
    isSetUp: said.set_up,
    reason: asString(said.reason),
    startupLine: { state, file: file && shortPath(file, home), lines: strings(line.lines) },
    leaveKey,
    leaveKeys: strings(said.leave_keys) ?? [leaveKey]
  }
}

const failureOf = (result: CliResult): string => result.message ?? 'The command failed without a reason.'

/** A start-up file that cannot be written is no failed command, only a warning in its answer. */
function complaintOf(result: CliResult): string | null {
  if (!result.ok) return failureOf(result)
  return result.extra?.startup_line === 'failed' ? (strings(result.extra.warnings)?.join(' ') || UNREADABLE) : null
}

export class SessionSetupService implements SessionSetupApi {
  private readonly deps: SessionSetupDeps
  /** Whose answer the section shows: a change has to reach the same account. */
  private shown: { named: string | null; isUsual: boolean } | null = null

  constructor(deps: SessionSetupDeps) {
    this.deps = deps
  }

  async get(): Promise<SessionSetupAnswer> {
    try {
      return await this.read()
    } catch (error) {
      return { setup: null, error: error instanceof Error ? error.message : String(error) }
    }
  }

  turnOn(): Promise<SessionSetupAnswer> {
    return this.change(['on', '--yes'])
  }

  turnOff(): Promise<SessionSetupAnswer> {
    return this.change(['off'])
  }

  setLeaveKey(key: string): Promise<SessionSetupAnswer> {
    return this.change(['config', '--leave-key', key])
  }

  /** The setup record lies beside the store, so another store than the usual may know of no setup. */
  private async read(): Promise<SessionSetupAnswer> {
    const named = await this.deps.namedStore()
    const own = await this.ask(false)
    this.shown = { named, isUsual: false }
    if (named === null || !own.setup || own.setup.isSetUp) return own
    const usual = await this.ask(true)
    if (!usual.setup?.isSetUp) return own
    this.shown = { named, isUsual: true }
    return usual
  }

  private async ask(isUsual: boolean): Promise<SessionSetupAnswer> {
    const result = await this.deps.cli.sessionsConfig(isUsual)
    if (!result.ok) return { setup: null, error: failureOf(result) }
    const setup = setupOf(result.extra, this.deps.home)
    return { setup, error: setup ? null : UNREADABLE }
  }

  private async change(args: string[]): Promise<SessionSetupAnswer> {
    let complaint: string | null
    try {
      if (!this.shown || this.shown.named !== (await this.deps.namedStore())) await this.read()
      complaint = complaintOf(await this.deps.cli.changeSessions(args, this.shown?.isUsual ?? false))
    } catch (error) {
      complaint = error instanceof Error ? error.message : String(error)
    }
    // Read also after a failure: a command that timed out may have worked.
    const { setup, error } = await this.get()
    this.deps.onChanged?.()
    return { setup, error: complaint ?? error }
  }
}
