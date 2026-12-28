// Starts agents through the session helper: a hidden terminal for the launcher, and what becomes of it.

import { basename } from 'node:path'
import type { IPty } from 'node-pty'
import type { AgentClient, AgentLaunchAttachment } from '../../../shared/agentLaunch'
import { notStartedAgainText, STARTED_WITH } from '../../../shared/bots/botText'
import type { TerminalFacts, TerminalSize } from '../../../shared/ipc'
import type { Clock } from './clock'
import { HiddenTerminal, type RunningTerminal } from './HiddenTerminal'
import { REOPEN_PROVES_MS, REOPEN_WAIT_MS, START_LOOK_EVERY_MS, START_WAIT_MS, START_WINDOW_COUNTS_MS, START_WINDOW_STAYS_MS } from './limits'
import { homeOf, type Account } from './places'
import type { Processes } from './processes'
import { isLive, type SessionRecordFile } from './record'
import { canHold, heldStartLine, isSwitchedOff, type CanHold, type HeldRuntime } from './runtime'

export interface HeldLauncherDeps {
  platform: string
  account: Account
  processes: Processes
  clock: Clock
  records: () => SessionRecordFile[]
  facts: () => TerminalFacts | null
  /** The data folder named in Settings, or null for the usual one. */
  store: () => Promise<string | null>
  open: (command: { file: string; args: string[] }, cwd: string, size: TerminalSize | undefined, store: string | null) => IPty
  /** The program that runs as `cfab` in this app. */
  cli: () => string
  /** Reads every record again. */
  refresh: () => void
  /** A start's own window no longer counts. */
  onChanged: () => void
}

export interface HeldStart {
  job: string
  client: AgentClient
  argv: string[]
  cwd: string
  work?: AgentLaunchAttachment
  size?: TerminalSize
  beforeSpawn?: () => Promise<void>
  /** The name that it will be given; the start itself does not carry it. */
  name?: string
  /** Called at once when it is known which session it is. */
  onHeld?: (id: string) => void
}

export type HeldStarted =
  | { by: 'helper'; id: string }
  /** The app has to hold it, in the terminal that is there already. */
  | { by: 'app'; terminal: RunningTerminal; reason: string }

type Outcome = HeldStarted | { by: 'nobody'; code: number; words: string }

/** The launcher's answer when it does not find the work it was given. */
const UNKNOWN_WORK = 2
const NOT_HELD = /this session is not held \((.+)\); starting/

export class HeldLauncher {
  private readonly deps: HeldLauncherDeps
  /** The windows that starts of this app still have in their sessions. */
  private readonly windows = new Map<string, HiddenTerminal>()
  /** The chosen names of starts whose session is not known yet, by the process of the launcher. */
  private readonly names = new Map<number, string>()

  constructor(deps: HeldLauncherDeps) {
    this.deps = deps
  }

  canHold(client: AgentClient): CanHold {
    return canHold(this.deps.platform, client, this.deps.account)
  }

  isSwitchedOff(): boolean {
    return isSwitchedOff(this.deps.account)
  }

  async start(runtime: HeldRuntime, start: HeldStart): Promise<HeldStarted> {
    let outcome = await this.once(runtime, start)
    if (outcome.by === 'nobody' && outcome.code === UNKNOWN_WORK && start.work) {
      outcome = await this.once(runtime, { ...start, work: undefined })
    }
    if (outcome.by !== 'nobody') return outcome
    throw new Error(outcome.words
      ? `The agent did not start: ${outcome.words}`
      : `The agent did not start. Its launcher ended with code ${outcome.code} and said nothing.`)
  }

  /** Whether the start's own window is still counted in the session's record. */
  hasWindow(id: string): boolean {
    return this.windows.has(id)
  }

  /** The name chosen for a session whose start has not been answered. */
  nameOf(id: string): string | undefined {
    return [...this.names].find(([launcher]) => this.sessionOf(launcher) === id)?.[1]
  }

  /** A view of the session is there, so its first window is not needed any more. */
  viewOpened(id: string): void {
    const terminal = this.windows.get(id)
    if (!terminal || terminal.exitCode !== null) return
    terminal.close()
  }

  private async once(runtime: HeldRuntime, start: HeldStart): Promise<Outcome> {
    const [file, ...args] = heldStartLine(runtime, start)
    const store = await this.deps.store()
    await start.beforeSpawn?.()
    const pty = this.deps.open({ file, args }, start.cwd, start.size, store)
    const terminal = new HiddenTerminal(pty, this.deps.facts)
    if (start.name) this.names.set(pty.pid, start.name)
    const until = this.deps.clock.now() + START_WAIT_MS
    const outcome = await this.lookUntil(terminal, () => this.outcomeOf(terminal, runtime, start.client, until))
    if (outcome.by === 'helper') {
      start.onHeld?.(outcome.id)
      this.keepWindow(outcome.id, terminal)
    }
    this.names.delete(pty.pid)
    return outcome
  }

  /** Looks again and again, and at once when the launcher has ended, until there is an answer. */
  private lookUntil<Answer>(terminal: HiddenTerminal, answerOf: () => Answer | null): Promise<Answer> {
    return new Promise((resolve) => {
      let stop = (): void => {}
      const look = (): void => {
        stop()
        const answer = answerOf()
        if (answer === null) {
          stop = this.deps.clock.after(START_LOOK_EVERY_MS, look)
          return
        }
        terminal.onEnd = () => {}
        resolve(answer)
      }
      terminal.onEnd = look
      look()
    })
  }

  /** `cfab sessions open`, which starts an ended session as the same one. Null when it runs, or why it does not. */
  async reopen(record: SessionRecordFile, size?: TerminalSize): Promise<string | null> {
    const { id } = record
    const store = await this.deps.store()
    const command = { file: this.deps.cli(), args: ['sessions', 'open', id] }
    const terminal = new HiddenTerminal(this.deps.open(command, homeOf(this.deps.account), size, store), this.deps.facts)
    const until = this.deps.clock.now() + REOPEN_WAIT_MS
    let runsSince: number | null = null
    const answer = await this.lookUntil(terminal, () => {
      if (terminal.exitCode !== null) this.deps.refresh()
      const now = this.deps.clock.now()
      const found = this.deps.records().find((each) => each.id === id)
      if (found && isLive(found, this.deps.processes)) {
        runsSince ??= now
        // An agent that no longer has the conversation starts, says so and ends.
        return found.status?.source === 'agent' || now - runsSince >= REOPEN_PROVES_MS ? { reason: null } : null
      }
      if (terminal.exitCode !== null) {
        const hasStarted = runsSince !== null || found?.ended?.at !== record.ended?.at
        const words = (terminal.lines().filter((line) => !line.startsWith(STARTED_WITH)).at(-1) ?? '').replace(/^cfab: /, '')
        if (hasStarted) return { reason: notStartedAgainText(words) }
        return { reason: words || `cfab sessions open ended with code ${terminal.exitCode} and said nothing.` }
      }
      return now < until ? null : { reason: 'It did not start again in time.' }
    })
    if (answer.reason === null) this.keepWindow(id, terminal)
    else terminal.close()
    return answer.reason
  }

  private outcomeOf(terminal: HiddenTerminal, runtime: HeldRuntime, client: AgentClient, until: number): Outcome | null {
    const id = this.sessionOf(terminal.pty.pid)
    if (id) return { by: 'helper', id }
    if (terminal.exitCode !== null) return { by: 'nobody', code: terminal.exitCode, words: terminal.lines().at(-1) ?? '' }
    if (this.isAgent(terminal.pty.pid, runtime, client)) {
      const reason = terminal.lines().flatMap((line) => NOT_HELD.exec(line)?.[1] ?? []).at(-1)
      return { by: 'app', terminal, reason: reason ?? 'the session helper started the agent directly' }
    }
    return this.deps.clock.now() < until ? null : { by: 'app', terminal, reason: 'the session helper wrote no record of it' }
  }

  /** A helper is its launcher's child as long as the launcher lives. */
  private sessionOf(launcher: number): string | undefined {
    return this.deps.records().find((record) => {
      const pid = record.helper?.pid
      return record.connection === 'held' && typeof pid === 'number' && isLive(record, this.deps.processes) &&
        this.deps.processes.facts(pid)?.parent === launcher
    })?.id
  }

  /** Before the launcher runs, the new process is for a moment a copy of this app, so the agent's name has to be there. */
  private isAgent(pid: number, runtime: HeldRuntime, client: AgentClient): boolean {
    const argv = this.deps.processes.argv(pid)
    return !argv.includes(runtime.entry) && argv.slice(0, 3).some((part) => basename(part) === client)
  }

  private keepWindow(id: string, terminal: HiddenTerminal): void {
    terminal.forget()
    this.windows.set(id, terminal)
    const stop = this.deps.clock.after(START_WINDOW_STAYS_MS, () => terminal.close())
    // The record says a moment later that the window has gone.
    const uncount = (): void => {
      stop()
      this.deps.clock.after(START_WINDOW_COUNTS_MS, () => {
        if (this.windows.get(id) !== terminal) return
        this.windows.delete(id)
        this.deps.onChanged()
      })
    }
    if (terminal.exitCode === null) terminal.onEnd = uncount
    else uncount()
  }
}
