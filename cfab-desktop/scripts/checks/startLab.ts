import { chmodSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import type { IPty } from 'node-pty'
import type { AgentCapabilityService } from '../../src/main/agents/AgentCapabilityService'
import { AgentLaunchCoordinator } from '../../src/main/sessions/AgentLaunchCoordinator'
import { HeldLauncher } from '../../src/main/sessions/held/HeldLauncher'
import type { Account } from '../../src/main/sessions/held/places'
import { SessionRegistry } from '../../src/main/sessions/SessionRegistry'
import { spawnSessionPty } from '../../src/main/sessions/spawn'
import type { AgentLaunchAttachment, AgentLaunchCommitArgs, AgentLaunchCommitResult, NonShellAgentType } from '../../src/shared/agentLaunch'
import { DEFAULT_SETTINGS, type AgentClient, type ReplayPiece, type SessionInfo, type SessionViewArgs, type Settings, type TerminalFacts } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { viewArgs } from './viewLab'
import { writeProcess } from './fixtures'
import { Lab, wait, type LabOptions } from './doubles'

export const PYTHON = '/bin/sh'
export const PLAIN = { model: { kind: 'cliDefault' as const }, effort: { kind: 'cliDefault' as const } }

/** What setup leaves in an account that can hold sessions. */
export function aHeldAccount(root: string, version: string | null = '1.0.3'): Account {
  const runtime = join(root, 'd/cfab/sessions')
  mkdirSync(runtime, { recursive: true })
  mkdirSync(join(root, 'c/cfab'), { recursive: true })
  writeFileSync(join(runtime, 'run.py'), '')
  writeFileSync(join(runtime, 'interpreter'), `${PYTHON}\n`)
  if (version !== null) writeFileSync(join(runtime, 'version'), `${version}\n`)
  return {
    env: { HOME: join(root, 'h'), XDG_DATA_HOME: join(root, 'd'), XDG_CONFIG_HOME: join(root, 'c'), XDG_STATE_HOME: join(root, 's'), XDG_RUNTIME_DIR: join(root, 'r') },
    uid: process.getuid?.() ?? 0
  }
}

/** A terminal in which nothing runs; its process is only in the made-up process folder. */
export class MadeUpTerminal {
  readonly pid: number
  readonly command: string[]
  readonly env: Record<string, string | undefined>
  readonly size: { cols: number; rows: number }
  readonly written: string[] = []
  readonly signals: string[] = []
  private readonly readers = new Set<(chunk: Buffer) => void>()
  private readonly ends = new Set<(event: { exitCode: number }) => void>()
  private isOver = false

  constructor(pid: number, command: string[], size: { cols: number; rows: number }, env: Record<string, string | undefined> = {}) {
    this.pid = pid
    this.env = env
    this.command = command
    this.size = size
  }

  onData = (reader: (chunk: Buffer) => void): { dispose: () => void } => {
    this.readers.add(reader)
    return { dispose: () => void this.readers.delete(reader) }
  }

  onExit = (listener: (event: { exitCode: number }) => void): { dispose: () => void } => {
    this.ends.add(listener)
    return { dispose: () => void this.ends.delete(listener) }
  }

  write = (text: string): void => void this.written.push(text)
  pause = (): void => {}
  resume = (): void => {}
  resize = (): void => {}

  kill = (signal = 'SIGHUP'): void => {
    this.signals.push(signal)
    this.end(129)
  }

  say(text: string): void {
    for (const reader of [...this.readers]) reader(Buffer.from(text))
  }

  end(exitCode: number): void {
    if (this.isOver) return
    this.isOver = true
    for (const listener of [...this.ends]) listener({ exitCode })
  }

  get isClosed(): boolean {
    return this.isOver
  }
}

export interface Wanted {
  job?: NonShellAgentType
  client?: AgentClient
  attachment?: AgentLaunchAttachment
  view?: Partial<SessionViewArgs>
  request?: string
  name?: string
}

export interface StartOptions {
  settings?: Partial<Settings>
  facts?: TerminalFacts
  hasAgyIndexSkill?: boolean
  lab?: LabOptions
  /** Changes the account before anything is started. */
  prepare?: (account: Account, root: string) => void
  /** Called instead of opening a terminal; the program cannot be started then. */
  refuses?: string
}

export const STOCK_ALERTS: AgentLaunchAttachment = { type: 'feature', ref: 'store-ops/stock-alerts' }

/** The app's whole way of starting an agent, with terminals that are moved by hand. */
export class StartLab {
  /** The changes of state that can raise a notification. */
  readonly told: [string, string][] = []
  readonly lab: Lab
  readonly registry: SessionRegistry
  readonly launcher: HeldLauncher
  readonly coordinator: AgentLaunchCoordinator
  readonly terminals: MadeUpTerminal[] = []
  readonly account: Account
  private flow = 0
  /** The process that the next terminal gets. */
  nextPid = 500

  constructor(throwaway: ThrowawayAccount, options: StartOptions = {}) {
    const settings: Settings = { ...DEFAULT_SETTINGS, agentLaunch: { ...DEFAULT_SETTINGS.agentLaunch, enabledClients: 'all' }, ...options.settings }
    const startTerminal = ((file: string, args: string[], given: { cols: number; rows: number; env: Record<string, string | undefined> }) => {
      if (options.refuses) throw new Error(options.refuses)
      const terminal = new MadeUpTerminal(this.nextPid, [file, ...args], { cols: given.cols, rows: given.rows }, given.env)
      this.nextPid += 100
      writeProcess(this.lab.proc, { pid: terminal.pid, start: terminal.pid, argv: terminal.command })
      this.terminals.push(terminal)
      return terminal as unknown as IPty
    }) as never
    this.registry = new SessionRegistry({
      getSettings: async () => settings,
      startTerminal,
      onSessionState: (session, state) => {
        this.told.push([session.id, state])
        this.lab.directory.changed()
      },
      onSessionRemoved: () => this.lab.directory.changed()
    })
    let account: Account | undefined
    this.lab = new Lab(throwaway, {
      app: this.registry,
      launcher: (lab) => {
        account = aHeldAccount(lab.root)
        options.prepare?.(account, lab.root)
        return new HeldLauncher({
          platform: 'linux',
          account,
          processes: lab.processes,
          clock: lab.clock,
          records: () => lab.store.all().map((entry) => entry.record),
          facts: () => options.facts ?? lab.held.knownFacts(),
          store: async () => null,
          open: (command, cwd, size, store) => spawnSessionPty({ agentType: 'agent', cwd, launchCommand: command, size, store, start: startTerminal }),
          cli: () => '/opt/app/cfab',
          refresh: () => lab.store.readAll(),
          onChanged: () => lab.directory.changed()
        })
      },
      ...options.lab
    })
    this.account = account as Account
    this.launcher = this.lab.launcher as HeldLauncher
    this.coordinator = new AgentLaunchCoordinator({
      settingsStore: { get: async () => structuredClone(settings), set: async () => structuredClone(settings) },
      capabilityService: {
        availability: async (client: AgentClient) => ({ available: true, executablePath: `/opt/${client}/versions/2.1.9`, version: '2.1.9' })
      } as unknown as AgentCapabilityService,
      sessionRegistry: this.lab.directory,
      hasAgyIndexSkill: async () => options.hasAgyIndexSkill ?? false
    })
  }

  get terminal(): MadeUpTerminal {
    const last = this.terminals.at(-1)
    if (!last) throw new Error('no terminal was opened')
    return last
  }

  async prepare({ job = 'planner', attachment, request }: Wanted = {}): Promise<string> {
    const intent = request === undefined ? { kind: 'none' as const } : { kind: 'literal' as const, text: request }
    const { launchRequestId } = await this.coordinator.prepare(1, {
      flowId: `flow-${(this.flow += 1)}`,
      source: { kind: 'new', agentType: job, attachment, cwd: this.lab.root, intent }
    })
    return launchRequestId
  }

  commitArgs(launchRequestId: string, { client = 'claude', view, name }: Wanted = {}): AgentLaunchCommitArgs {
    return { launchRequestId, client, choices: PLAIN, saveDefaults: false, view: view && viewArgs('likely', { facts: null, ...view }), name }
  }

  /** Commits, and lets it go as far as it can without anything happening. */
  async start(wanted: Wanted = {}): Promise<Commit> {
    const commit = new Commit(this.coordinator.commit(1, this.commitArgs(await this.prepare(wanted), wanted)))
    await wait()
    return commit
  }

  /** The record that the helper of *launcher* writes. */
  record(id: string, launcher: number, over: Record<string, unknown> = {}): number {
    const live = this.lab.live(over)
    const { pid } = live.helper as { pid: number }
    writeProcess(this.lab.proc, { pid, start: pid, parent: launcher })
    this.lab.write(id, { ...live, windows: { open: 1 } })
    return pid
  }

  /** The launcher made way for the agent, in the same process. */
  becomes(terminal: MadeUpTerminal, argv: string[]): void {
    writeProcess(this.lab.proc, { pid: terminal.pid, start: terminal.pid, argv })
  }

  async close(): Promise<void> {
    await this.registry.killAll()
  }
}

export class Commit {
  result: AgentLaunchCommitResult<SessionInfo> | null = null

  constructor(promise: Promise<AgentLaunchCommitResult<SessionInfo>>) {
    void promise.then((result) => { this.result = result })
  }

  get isAnswered(): boolean {
    return this.result !== null
  }

  get session(): SessionInfo {
    if (this.result?.kind !== 'created') throw new Error(`the commit answered ${JSON.stringify(this.result)}`)
    return this.result.session
  }

  get failure(): string {
    if (this.result?.kind !== 'preProcessFailed') throw new Error(`the commit answered ${JSON.stringify(this.result)}`)
    return this.result.message
  }
}

export async function withStarts(account: ThrowawayAccount, options: StartOptions, check: (lab: StartLab) => Promise<void>): Promise<void> {
  const lab = new StartLab(account, options)
  try {
    await lab.lab.begin()
    await check(lab)
  } finally {
    await lab.close()
  }
}

export function replayText(pieces: readonly ReplayPiece[]): string {
  return Buffer.concat(pieces.map(({ bytes }) => bytes)).toString()
}

export function makeUnrunnable(path: string): void {
  chmodSync(path, 0o600)
}

export function removeFile(path: string): void {
  rmSync(path)
}

export function putFile(path: string, text = ''): void {
  mkdirSync(dirname(path), { recursive: true })
  writeFileSync(path, text)
}
