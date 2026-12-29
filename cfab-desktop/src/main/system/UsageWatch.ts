// Asks Claude Code and Antigravity how much of the subscription is left. Each ask starts their program, so it is done rarely.

import { tmpdir } from 'node:os'
import {
  parseAgyUsage, parseClaudeUsage, refusedUsage, USAGE_CLIENTS,
  type UsageAnswer, type UsageClient, type UsageReading, type UsageSettings, type UsageView
} from '../../shared/usage'
import type { SessionInfo } from '../../shared/ipc'
import { ClientRefusedError } from '../agents/AgentCapabilityService'
import type { Clock } from '../sessions/held/clock'

export const USAGE_EVERY_MS = 300_000
/** At most this often when bots finish, or when the panel is opened again and again. */
export const USAGE_REST_MS = 60_000
export const USAGE_LIMIT_MS = 30_000

/** Without a session, hooks and MCP servers. The user's own settings stay, as they can name another account. */
const QUESTIONS: Record<UsageClient, string[]> = {
  claude: ['-p', '--output-format', 'json', '--no-session-persistence', '--strict-mcp-config', '--setting-sources', 'user', '--settings', '{"disableAllHooks":true}', '/usage'],
  agy: ['usage', '--json']
}

export interface UsageWatchDeps {
  clock: Clock
  env: NodeJS.ProcessEnv
  settings: () => Promise<UsageSettings>
  /** Rejects when the program is not installed. */
  find: (client: UsageClient) => Promise<string>
  run: (executable: string, argv: string[], cwd: string, env: NodeJS.ProcessEnv, limitMs: number) => Promise<string>
  /** Nobody reads the numbers while every window is hidden. */
  isSeen: () => boolean
  onChanged: (view: UsageView) => void
}

type BotState = Pick<SessionInfo, 'id' | 'look' | 'client'>

export class UsageWatch {
  private readonly deps: UsageWatchDeps
  private readonly env: NodeJS.ProcessEnv
  private readonly readings = new Map<UsageClient, UsageReading>()
  private readonly asking = new Map<UsageClient, Promise<void>>()
  private readonly takeBack = new Map<UsageClient, () => void>()
  /** Came due while no window was seen. */
  private readonly missed = new Set<UsageClient>()
  private working = new Map<string, UsageClient>()
  private isRunning = false

  constructor(deps: UsageWatchDeps) {
    this.deps = deps
    this.env = { ...deps.env, CFAB_SESSIONS_RECORD: 'off' }
    // A program that is signed out must not open a browser from the background.
    delete this.env.DISPLAY
    delete this.env.WAYLAND_DISPLAY
  }

  start(): void {
    this.isRunning = true
    void this.settingsChanged()
  }

  stop(): void {
    this.isRunning = false
    for (const takeBack of this.takeBack.values()) takeBack()
    this.takeBack.clear()
  }

  view(): UsageView {
    return { readings: USAGE_CLIENTS.flatMap((client) => this.readings.get(client) ?? []), isChecking: this.asking.size > 0 }
  }

  async settingsChanged(): Promise<void> {
    const settings = await this.deps.settings()
    if (!this.isRunning) return
    let isChanged = false
    for (const client of USAGE_CLIENTS) {
      if (settings[client] === this.readings.has(client)) continue
      isChanged = true
      if (settings[client]) {
        this.readings.set(client, { client, state: 'checking', limits: [], reason: null, checkedAt: null })
        void this.ask(client)
      } else {
        this.readings.delete(client)
        this.missed.delete(client)
        this.takeBack.get(client)?.()
        this.takeBack.delete(client)
      }
    }
    if (isChanged) this.deps.onChanged(this.view())
  }

  /** The user looks at a window again, which is when numbers may have become old. */
  windowSeen(): void {
    for (const client of [...this.missed]) void this.ask(client)
    this.askOlderThan(USAGE_EVERY_MS)
  }

  /** The user asks for the numbers; an answer that has just come is new enough. */
  async refresh(): Promise<UsageView> {
    this.askOlderThan(USAGE_REST_MS)
    await Promise.all(this.asking.values())
    return this.view()
  }

  botsChanged(bots: readonly BotState[]): void {
    const now = new Map<string, UsageClient>()
    for (const { id, look, client } of bots) {
      if (look === 'working' && (client === 'claude' || client === 'agy')) now.set(id, client)
    }
    const finished = new Set([...this.working].filter(([id]) => !now.has(id)).map(([, client]) => client))
    this.working = now
    for (const client of finished) this.askSoon(client)
  }

  private askOlderThan(age: number): void {
    for (const { client, checkedAt } of this.readings.values()) {
      if (checkedAt === null || this.deps.clock.now() - checkedAt >= age) void this.ask(client)
    }
  }

  private askSoon(client: UsageClient): void {
    const checkedAt = this.readings.get(client)?.checkedAt
    if (checkedAt === undefined || checkedAt === null) return
    this.plan(client, Math.max(0, checkedAt + USAGE_REST_MS - this.deps.clock.now()))
  }

  private plan(client: UsageClient, ms: number): void {
    this.takeBack.get(client)?.()
    this.takeBack.set(client, this.deps.clock.after(ms, () => {
      this.takeBack.delete(client)
      if (this.deps.isSeen()) void this.ask(client)
      else this.missed.add(client)
    }))
  }

  private ask(client: UsageClient): Promise<void> {
    const running = this.asking.get(client)
    if (running) return running
    this.missed.delete(client)
    const asked = this.answer(client).then((answer) => {
      this.asking.delete(client)
      // It may have been turned off meanwhile.
      if (!this.isRunning || !this.readings.has(client)) return
      this.readings.set(client, { client, ...answer, checkedAt: this.deps.clock.now() })
      this.plan(client, USAGE_EVERY_MS)
      this.deps.onChanged(this.view())
    })
    this.asking.set(client, asked)
    this.deps.onChanged(this.view())
    return asked
  }

  private async answer(client: UsageClient): Promise<UsageAnswer> {
    let executable: string
    try {
      executable = await this.deps.find(client)
    } catch {
      return { state: 'absent', limits: [], reason: 'It is not installed.' }
    }
    try {
      const stdout = await this.deps.run(executable, QUESTIONS[client], tmpdir(), this.env, USAGE_LIMIT_MS)
      return client === 'claude'
        ? parseClaudeUsage(stdout, this.deps.clock.now(), Intl.DateTimeFormat().resolvedOptions().timeZone)
        : parseAgyUsage(stdout)
    } catch (error) {
      const isLate = error instanceof Error && error.message.includes('timed out')
      if (isLate) return { state: 'unknown', limits: [], reason: 'It did not answer in time.' }
      return refusedUsage(error instanceof ClientRefusedError ? error.output : '')
    }
  }
}
