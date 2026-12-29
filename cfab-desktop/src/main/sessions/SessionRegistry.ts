// Owns every `node-pty` session in the main process. The renderer reaches them only through the `sessions.*`
// IPC handlers (`ipc/sessionHandlers.ts`).

import { randomUUID } from 'node:crypto'
import { stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import type { IPty } from 'node-pty'
import type { WebContents } from 'electron'
import type {
  AgentLaunchStartupState,
  ReplayPiece,
  Settings,
  SessionInfo,
  AgentLaunchMetadata,
  SessionSpawnArgs,
  SessionState,
  SessionStateMeta,
  SessionViewRole
} from '../../shared/ipc'
import type { ActivityCorrelationInput } from '../../shared/types/topics'
import { madeName } from '../../shared/bots/appSessionName'
import { namedCfabDir } from '../store/readScope'
import { spawnSessionPty, type StartTerminal } from './spawn'
import type { RunningTerminal } from './held/HiddenTerminal'
import { LAUNCH_OBSERVATION_MS } from './held/limits'
import { ScrollbackRing } from './scrollback'
import { SessionSinkManager } from './sinks'
import { InteractiveBackpressureTracker } from './backpressure'
import { SessionStateDetector } from './stateDetect'
import { initialLaunchStartup, reduceLaunchStartup } from './launchStartupState'
import { deriveEpicSlug, describeCorrelation, matchesAttachment } from './attachmentMatch'

/** node-pty types `onData` as strings, but with `encoding: null` it yields `Buffer`s; this is the one cast. */
function onPtyDataBuffer(pty: IPty, listener: (chunk: Buffer) => void): void {
  ;(pty.onData as unknown as (cb: (chunk: Buffer) => void) => void)(listener)
}

/** How long a signal gets to produce an exit before the wait gives up, so that quit cannot hang. */
const PTY_EXIT_GRACE_MS = 2000

/**
 * Longer than the above: a kill the user asked for gives the agent CLI, which leads the pty, time to flush
 * and stop its children before SIGKILL.
 */
const KILL_SIGHUP_GRACE_MS = 5000

interface SessionRecord {
  info: SessionInfo
  pty: IPty
  /** When the pty last produced output. */
  lastOutputAt: number
  /** The last watcher event under the session's attachment; shown only while no newer output has arrived. */
  lastCorrelatedAt?: number
  lastCorrelatedLine?: string
  ring: ScrollbackRing
  sinkManager: SessionSinkManager
  /** Pauses the pty when an interactive view falls behind. */
  backpressure: InteractiveBackpressureTracker
  stateDetector: SessionStateDetector
  launchTimer?: NodeJS.Timeout
}

interface InternalSessionSpawnArgs extends SessionSpawnArgs {
  beforeSpawn?: () => Promise<void>
  executable?: string
  argv?: string[]
  launchMetadata?: AgentLaunchMetadata
  view?: { cols: number; rows: number }
  running?: RunningTerminal
  notHeld?: string
  name?: string
}

export interface SessionRegistryDeps {
  /** A stand-in for the terminal, where no process may be started. */
  startTerminal?: StartTerminal
  /** Read at each spawn, so a new scrollback size applies to later sessions, not to running ones. */
  getSettings: () => Promise<Settings>
  /** Called on every state change, so the main process can react (notifications) without a view. */
  onSessionState?: (session: SessionInfo, state: SessionState, meta?: SessionStateMeta) => void
  /** Fires after every view is detached and the record dropped. */
  onSessionRemoved?: (id: string) => void
  /** Main-owned startup projection broadcast; never derived by a renderer. */
  onLaunchState?: (id: string, launchStartup: AgentLaunchStartupState | undefined) => void
}

function describeRecency(lastOutputAt: number): string {
  const deltaMs = Date.now() - lastOutputAt
  if (deltaMs < 2000) return 'active'
  const deltaSec = Math.round(deltaMs / 1000)
  if (deltaSec < 60) return `last output ${deltaSec}s ago`
  const deltaMin = Math.round(deltaSec / 60)
  return `last output ${deltaMin}m ago`
}

/** The watcher's line while it is at least as new as the last output, else recency; computed at read time. */
function computeLastActivity(record: SessionRecord): string {
  if (
    record.lastCorrelatedLine !== undefined &&
    record.lastCorrelatedAt !== undefined &&
    record.lastCorrelatedAt >= record.lastOutputAt
  ) {
    return record.lastCorrelatedLine
  }
  return describeRecency(record.lastOutputAt)
}

/** Expands a leading `~` and verifies the directory still exists -- a configured-then-deleted `defaultCwd` degrades to the `homedir()` fallback instead of failing every spawn. */
async function resolveDefaultCwd(defaultCwd: string | null): Promise<string | null> {
  const trimmed = defaultCwd?.trim()
  if (!trimmed) return null
  const expanded = trimmed === '~' ? homedir() : trimmed.replace(/^~(?=[/\\])/, homedir())
  try {
    return (await stat(expanded)).isDirectory() ? expanded : null
  } catch {
    return null
  }
}

export class SessionRegistry {
  private readonly deps: SessionRegistryDeps
  private readonly sessions = new Map<string, SessionRecord>()

  constructor(deps: SessionRegistryDeps) {
    this.deps = deps
  }

  async spawn(args: SessionSpawnArgs): Promise<SessionInfo> {
    return this.spawnRecord(args)
  }

  async createAgentSession(args: {
    agentType: Exclude<SessionInfo['agentType'], 'shell'>
    attachment?: SessionInfo['attachment']
    cwd: string
    executable: string
    argv: string[]
    launchMetadata: AgentLaunchMetadata
    beforeSpawn?: () => Promise<void>
    view?: { cols: number; rows: number }
    /** A terminal in which the agent runs already. */
    running?: RunningTerminal
    notHeld?: string
    name?: string
  }): Promise<SessionInfo> {
    return this.spawnRecord({ ...args })
  }

  /** Null brings back the name that CFAB makes. */
  rename(id: string, name: string | null): void {
    const info = this.sessions.get(id)?.info
    if (!info) return
    const made = info.nameWithout ?? info.name
    Object.assign(info, name === null ? { name: made, nameWithout: null } : { name, nameWithout: made })
  }

  relink(id: string, attachment: SessionInfo['attachment']): void {
    const info = this.sessions.get(id)?.info
    if (info) Object.assign(info, { attachment, epicSlug: deriveEpicSlug(attachment) })
  }

  setLaunchDefaultsSave(id: string, defaultsSave: import('../../shared/ipc').DefaultsSaveResult): void {
    const record = this.sessions.get(id)
    if (!record) return
    record.info.defaultsSave = structuredClone(defaultsSave)
    // The launch-state event is a state-only refetch signal and does not
    // attach this consumer to the raw PTY stream.
    this.deps.onLaunchState?.(id, record.info.launchStartup)
  }

  private async spawnRecord(args: InternalSessionSpawnArgs): Promise<SessionInfo> {
    const id = randomUUID()
    // Read first: the ring must be sized before `onData` is subscribed.
    const settings = await this.deps.getSettings()
    const cwd = args.cwd ?? (await resolveDefaultCwd(settings.defaultCwd)) ?? homedir()
    const ring = new ScrollbackRing(settings.scrollbackRingSize)
    // Only interactive views' bytes and acks reach this (see backpressure.ts).
    const backpressure = new InteractiveBackpressureTracker({
      onPause: () => pty.pause(),
      onResume: () => pty.resume()
    })
    const sinkManager = new SessionSinkManager(id, {
      onInteractiveFlush: (viewId, byteLength) => backpressure.recordSent(viewId, byteLength),
      onDetach: (viewId) => backpressure.detachView(viewId),
      // Each view takes its replay snapshot when it attaches (see sinks.ts).
      snapshotRing: () => ring.pieces(),
      onAnswered: () => ring.markAnswered()
    })

    const startedAt = Date.now()
    const client = args.launchMetadata?.client
    const made = madeName(args.agentType, client, args.attachment, cwd)
    const info: SessionInfo = {
      id,
      name: args.name ?? made,
      hold: 'app',
      client,
      job: args.agentType === 'shell' || args.agentType === 'agent' ? null : args.agentType,
      look: 'working',
      need: null,
      since: startedAt,
      statusFrom: 'app',
      openElsewhere: 0,
      place: startedAt,
      sameConversation: [],
      requests: [],
      helpers: [],
      isConversationThere: null,
      step: null,
      doing: '',
      nameWithout: args.name ? made : null,
      canReopen: false,
      agentType: args.agentType,
      attachment: args.attachment,
      cwd,
      spawnedAt: startedAt,
      state: 'running',
      stagedCommand: args.stagedCommand,
      epicSlug: deriveEpicSlug(args.attachment),
      lastActivity: 'active',
      launchMetadata: args.launchMetadata,
      notHeld: args.notHeld,
      launchStartup: args.launchMetadata ? initialLaunchStartup(args.launchMetadata, Date.now()) : undefined
    }

    // `onTransition` is the one place where `info.state` is written and broadcast, exit included.
    const stateDetector = new SessionStateDetector({
      isShell: args.agentType === 'shell',
      getThresholds: async () => (await this.deps.getSettings()).waitingDetectionThresholds,
      onTransition: (state, meta) => {
        if (state !== info.state) info.since = Date.now()
        info.state = state
        info.guessedWords = state === 'waiting-for-input' ? meta?.promptExcerpt : undefined
        sinkManager.broadcastState({ id, state, meta })
        this.deps.onSessionState?.(info, state, meta)
      }
    })

    // `beforeSpawn` rechecks cwd and the Restart source. The spawn must follow it directly, so nothing changes between.
    const pty = args.running?.pty ?? await (async () => {
      try {
        await args.beforeSpawn?.()
        return spawnSessionPty({
          agentType: args.agentType,
          cwd,
          claudeArgs: settings.claudeArgs,
          store: namedCfabDir(settings),
          start: this.deps.startTerminal,
          size: args.view,
          launchCommand:
            args.executable && args.argv ? { file: args.executable, args: [...args.argv] } : undefined
        })
      } catch (error) {
        stateDetector.stop()
        throw error
      }
    })()

    const record: SessionRecord = {
      info,
      pty,
      lastOutputAt: Date.now(),
      ring,
      sinkManager,
      backpressure,
      stateDetector
    }
    this.sessions.set(id, record)
    try {
      if (info.launchStartup) {
        record.launchTimer = setTimeout(() => {
          info.launchStartup = reduceLaunchStartup(info.launchStartup, {
            type: 'observation-timeout',
            at: Date.now()
          })
          this.deps.onLaunchState?.(id, info.launchStartup)
        }, LAUNCH_OBSERVATION_MS)
      }

      // Keep this the only `onData` subscription on the pty; new consumers go inside it.
      const read = (chunk: Buffer): void => {
        stateDetector.recordChunk(chunk)
        record.lastOutputAt = Date.now()
        ring.append(chunk, pty.cols, pty.rows)
        sinkManager.broadcastData(chunk)
      }
      const ended = (exitCode: number): void => {
        clearTimeout(record.launchTimer)
        if (info.launchStartup) {
          info.launchStartup = reduceLaunchStartup(info.launchStartup, {
            type: 'exit',
            at: Date.now(),
            exitCode
          })
          this.deps.onLaunchState?.(id, info.launchStartup)
        }
        stateDetector.markExited(exitCode)
      }
      const before = args.running?.take()
      onPtyDataBuffer(pty, read)
      pty.onExit(({ exitCode }) => ended(exitCode))
      if (before) read(before.shown)
      if (before && before.exitCode !== null) ended(before.exitCode)
    } catch (error) {
      info.launchWarnings = [
        `The process was created, but session bookkeeping was incomplete: ${error instanceof Error ? error.message : String(error)}`
      ]
    }

    return { ...info, lastActivity: computeLastActivity(record) }
  }

  /**
   * Terminates, then removes. SIGKILL follows because `remove` refuses a live record and a TUI may trap SIGHUP.
   * Only the pty's leader is signalled, so a child outside its process group can outlive it. Windows has no signals.
   */
  async kill(id: string): Promise<void> {
    await this.terminate(id, KILL_SIGHUP_GRACE_MS)
    const record = this.sessions.get(id)
    if (!record) return
    if (record.info.state !== 'exited' && process.platform !== 'win32') {
      await this.signalAndAwaitExit(record, 'SIGKILL')
    }
    if (record.info.state !== 'exited') {
      throw new Error('It did not end: its process survived both signals.')
    }
    this.remove(id)
  }

  /**
   * Views are detached before the record goes, so none hears of a session that is gone.
   * An unknown id is no error: a second window may close it too.
   */
  remove(id: string): void {
    const record = this.sessions.get(id)
    if (!record) return
    if (record.info.state !== 'exited') throw new Error('sessions.remove rejected: session is not exited')
    record.sinkManager.detachAll()
    clearTimeout(record.launchTimer)
    this.sessions.delete(id)
    this.deps.onSessionRemoved?.(id)
  }

  /**
   * Keeps the record. Resolves when it is `exited` (or the wait gives up), not when the signal is sent: the app
   * quits right after `killAll()`.
   */
  private async terminate(id: string, graceMs = PTY_EXIT_GRACE_MS): Promise<void> {
    const record = this.sessions.get(id)
    if (!record) return
    if (record.info.state === 'exited') return
    await this.signalAndAwaitExit(record, undefined, graceMs)
  }

  /**
   * Resolving does not prove that the process died, as the wait gives up after `graceMs`; check the state.
   * Without `signal`, node-pty sends its default, the only form that works on Windows.
   */
  private async signalAndAwaitExit(
    record: SessionRecord,
    signal?: NodeJS.Signals,
    graceMs = PTY_EXIT_GRACE_MS
  ): Promise<void> {
    await new Promise<void>((resolve) => {
      let timer: ReturnType<typeof setTimeout> | null = null
      let settled = false
      const settle = (): void => {
        if (settled) return
        settled = true
        if (timer) clearTimeout(timer)
        disposable.dispose()
        resolve()
      }
      timer = setTimeout(settle, graceMs)
      const disposable = record.pty.onExit(() => settle())
      if (signal) record.pty.kill(signal)
      else record.pty.kill()
    })
  }

  /** Interactive views only, enforced here. It throws so that a passive caller does not lose keystrokes silently. */
  write(id: string, webContents: WebContents, data: string): void {
    const record = this.sessions.get(id)
    if (!record) return
    this.assertInteractive(record, webContents, 'sessions.write')
    // Before the write: a fast shell can echo within it.
    record.stateDetector.typed(data)
    record.pty.write(data)
  }

  /** Takes (cols, rows), in that order. Interactive views only, like `write`. */
  resize(id: string, webContents: WebContents, cols: number, rows: number): void {
    const record = this.sessions.get(id)
    if (!record) return
    this.assertInteractive(record, webContents, 'sessions.resize')
    record.pty.resize(cols, rows)
  }

  private assertInteractive(record: SessionRecord, webContents: WebContents, channel: string): void {
    if (record.sinkManager.getRole(webContents.id) !== 'interactive') {
      throw new Error(`${channel} rejected: caller is not an interactive view for this session (locked D10)`)
    }
  }

  /** The quit path: terminates without removing, so no window being torn down is closed or told of a removal. */
  async killAll(): Promise<void> {
    await Promise.all(Array.from(this.sessions.keys()).map((id) => this.terminate(id)))
  }

  /** In spawn order. A session that exited by itself stays listed until it is removed. */
  async list(): Promise<SessionInfo[]> {
    return this.present()
  }

  /** The same without waiting. */
  present(): SessionInfo[] {
    return Array.from(this.sessions.values()).map((record) => ({
      ...record.info,
      lastActivity: computeLastActivity(record)
    }))
  }

  /** Records a watcher event on each session attached to the same entity. */
  correlateActivity(input: ActivityCorrelationInput): void {
    const now = Date.now()
    for (const record of this.sessions.values()) {
      if (!matchesAttachment(record.info.attachment, input.entityRef)) continue
      record.lastCorrelatedAt = now
      record.lastCorrelatedLine = describeCorrelation(input)
    }
  }

  /**
   * For a view that is joining, returns the snapshot taken at its `attach()`, so that replay and live output meet
   * without a gap or an overlap. Otherwise the ring as it is now; empty for an unknown id.
   */
  getScrollback(id: string, webContents?: WebContents): ReplayPiece[] {
    const record = this.sessions.get(id)
    if (!record) return []
    if (webContents) {
      const replay = record.sinkManager.consumeReplay(webContents.id)
      if (replay !== undefined) return replay
    }
    return record.ring.pieces()
  }

  /** The number of the process in a session's terminal. */
  processOf(id: string): number | undefined {
    return this.sessions.get(id)?.pty.pid
  }

  has(id: string): boolean {
    return this.sessions.has(id)
  }

  /** Registers a view for `session:data` and `session:state`. */
  attachView(id: string, webContents: WebContents, role: SessionViewRole): void {
    this.sessions.get(id)?.sinkManager.attach(webContents, role)
  }

  /** A view is also detached when its webContents is destroyed (`sinks.ts`). */
  detachView(id: string, webContents: WebContents): void {
    this.sessions.get(id)?.sinkManager.detach(webContents.id)
  }

  /** `undefined` if this webContents is not attached to the session. */
  getViewRole(id: string, webContents: WebContents): SessionViewRole | undefined {
    return this.sessions.get(id)?.sinkManager.getRole(webContents.id)
  }

  /** Acks from a view that is not tracked (passive or detached) are ignored. */
  recordAck(id: string, webContents: WebContents, n: number): void {
    this.sessions.get(id)?.backpressure.recordAck(webContents.id, n)
  }
}
