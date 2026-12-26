// The facade + sole owner of every `node-pty` session (RD d6-session-core
// R1, locked D7). Main-process only -- the sandboxed renderer never
// imports `node-pty`/`child_process` and reaches sessions exclusively
// through `window.cfab.sessions.*` (R9's IPC handlers, wired last). No
// other main-process module holds a PTY handle; `spawn.ts` is this file's
// only `node-pty` call site.
//
// Built incrementally across the plan's steps, same convention as D:4's
// `WatcherService.ts`: this file lands the session map + spawn/kill
// lifecycle (step 2, R1), the scrollback ring wiring (step 3, R2 ring
// portion / R10), the sink fan-out + attach/detach (step 4, R2 sink
// portion / R9 transport), ACK backpressure wiring (step 5, R3), the
// four-state detector wiring (step 6, R5), the D:4 last-activity
// correlation tap (step 7, R6; the epic-slug derivation itself landed
// already in step 2 alongside the typed record), and the staged-command
// write + the D10 write/resize gate + the quit-lifecycle signal (step 8,
// R8/R9/R10). The `ipcMain.handle`/preload/registrar wiring for the
// `sessions.*` surface this class now fully backs lives in
// `src/main/ipc/sessionHandlers.ts` (also step 8).

import { randomUUID } from 'node:crypto'
import { stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import type { IPty } from 'node-pty'
import type { WebContents } from 'electron'
import type {
  AgentLaunchStartupState,
  Settings,
  SessionInfo,
  AgentLaunchMetadata,
  SessionSpawnArgs,
  SessionState,
  SessionStateMeta,
  SessionViewRole
} from '../../shared/ipc'
import type { ActivityCorrelationInput } from '../../shared/types/topics'
import { spawnSessionPty } from './spawn'
import { ScrollbackRing } from './scrollback'
import { SessionSinkManager } from './sinks'
import { InteractiveBackpressureTracker } from './backpressure'
import { SessionStateDetector } from './stateDetect'
import { initialLaunchStartup, reduceLaunchStartup } from './launchStartupState'
import { deriveEpicSlug, matchesAttachment } from './attachmentMatch'

/**
 * Subscribes to a pty's data stream as `Buffer` chunks. node-pty's own
 * typings hard-code `onData: IEvent<string>` regardless of the `encoding`
 * option; with `encoding:null` (set in `spawn.ts`) the runtime value is
 * actually a `Buffer` (RD R1/R2 -- bytes stay bytes, `pty.onData` yields a
 * `Buffer`, never a decoded string). This cast is the one place that
 * .d.ts/runtime mismatch is bridged -- every consumer downstream of this
 * function only ever sees a real `Buffer`.
 */
function onPtyDataBuffer(pty: IPty, listener: (chunk: Buffer) => void): void {
  ;(pty.onData as unknown as (cb: (chunk: Buffer) => void) => void)(listener)
}

/** One conservative observation window; it never triggers a PTY write. */
const LAUNCH_OBSERVATION_MS = 30_000

/** The zombie fallback's bound: how long a signal gets to produce an exit before the wait lapses and the caller proceeds regardless. */
const PTY_EXIT_GRACE_MS = 2000

/**
 * How long `kill` lets SIGHUP work before escalating -- deliberately longer than the zombie fallback, because the two
 * bounds do different jobs. That one exists so quit can never hang; this one is a clean-shutdown deadline for a
 * foreground kill the user is watching a spinner for, and `spawn.ts` execs the agent CLI directly, so the pty leader
 * IS the process that needs those seconds to flush and tear its children down.
 */
const KILL_SIGHUP_GRACE_MS = 5000

/** Internal per-session bookkeeping -- not an IPC shape (that's `SessionInfo`, `list()`'s return type). */
interface SessionRecord {
  info: SessionInfo
  pty: IPty
  /** `Date.now()` of the most recent `onData` chunk -- the base signal for R6's last-activity derivation (recent output -> active). */
  lastOutputAt: number
  /** Set when a D:4 correlation event fires under this session's attachment (RD R6) -- `computeLastActivity` prefers this line over the recency fallback only while it is at least as fresh as `lastOutputAt`; newer raw output always eventually supersedes a stale correlation. */
  lastCorrelatedAt?: number
  lastCorrelatedLine?: string
  /** The bounded scrollback ring (RD R2/R10) -- appended to on every `onData` chunk, read back by `getScrollback`/the sink manager's replay-then-live delivery. */
  ring: ScrollbackRing
  /** Per-session fan-out to every attached view (RD R2/R9) -- the abstracted sink, `webContents.send` baseline backing. */
  sinkManager: SessionSinkManager
  /** Per-interactive-view ACK backpressure (RD R3) -- `pty.pause()`/`resume()` at the VS Code watermarks. */
  backpressure: InteractiveBackpressureTracker
  /** The four-state machine + waiting-for-input heuristic (RD R5). */
  stateDetector: SessionStateDetector
  launchTimer?: NodeJS.Timeout
}

interface InternalSessionSpawnArgs extends SessionSpawnArgs {
  beforeSpawn?: () => Promise<void>
  executable?: string
  argv?: string[]
  launchMetadata?: AgentLaunchMetadata
}

export interface SessionRegistryDeps {
  /**
   * Live settings lookup (mirrors `WatcherService`'s `getCfabDir`
   * convention). Read once per `spawn()` call to size that session's
   * scrollback ring (RD R10: `scrollback-ring-size` is a SettingsStore
   * value) -- a `SettingsStore.set(...)` change takes effect for every
   * session spawned from that point on, not retroactively for an
   * already-running session's ring (resizing a live ring is not something
   * any acceptance criterion asks for; each session's bound is fixed at
   * spawn time, which is also when `ScrollbackRing.setMaxBytes` would need
   * a caller to justify running it).
   */
  getSettings: () => Promise<Settings>
  /**
   * Cross-feature integration hook (RD d14-ambient-layer R3), mirroring
   * this same interface's `onCorrelationInput`-precedent shape (D:4's own
   * "wired... in a later commit" pattern in `main/index.ts`): called on
   * EVERY `session:state` transition, alongside (never instead of) the
   * `sinkManager.broadcastState` push to attached renderer views, so
   * `NotificationService` (main-process-only, cannot itself listen on a
   * renderer-bound `webContents.send`) can react to a session reaching
   * `waiting-for-input` without this feature re-detecting the transition
   * itself. Optional/lazy by construction -- absent, every session's
   * lifecycle behaves exactly as before this hook existed.
   */
  onSessionState?: (session: SessionInfo, state: SessionState, meta?: SessionStateMeta) => void
  /** Fires once per `remove`, after every attached view is detached and the record dropped -- `main/index.ts` closes the session's pop-out window and broadcasts `session:removed` from here. */
  onSessionRemoved?: (id: string) => void
  /** Main-owned startup projection broadcast; never derived by a renderer. */
  onLaunchState?: (id: string, launchStartup: AgentLaunchStartupState | undefined) => void
}

/** The pure PTY-output-recency fallback (RD R6). */
function describeRecency(lastOutputAt: number): string {
  const deltaMs = Date.now() - lastOutputAt
  if (deltaMs < 2000) return 'active'
  const deltaSec = Math.round(deltaMs / 1000)
  if (deltaSec < 60) return `last output ${deltaSec}s ago`
  const deltaMin = Math.round(deltaSec / 60)
  return `last output ${deltaMin}m ago`
}

/**
 * RD R6's last-activity derivation: PTY-output recency is the base
 * signal, enriched by a D:4 correlation line ("writing RDs", "writing
 * grail" per handoff §6) ONLY while that correlation is at least as fresh
 * as the last raw output -- so a session that starts producing output
 * again always eventually falls back to recency on its own, without this
 * function (or `correlateActivity`) needing to explicitly "clear" a stale
 * correlation. Computed lazily (at `list()`/`spawn()`-return time) rather
 * than cached on write, so the recency text is never staler than the
 * caller's own read.
 */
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

/**
 * A human-readable last-activity line from a D:4 correlation event (RD
 * R6; handoff §6's "writing RDs"/"writing grail" examples). D:4's
 * coalesced `ActivityCorrelationInput` is coarser than those per-artifact
 * examples (a feature's topic covers its whole rds/plans/grail subtree,
 * not which file specifically changed within it) -- this renders the best
 * available description at that granularity. Deliberately does NOT import
 * D:4's own `activityClassifier.ts` `classify()` helper (main-process
 * internal to that feature) -- D:6 consumes only the correlation-input
 * SHAPE (`src/shared/types/topics.ts`), never D:4 internals.
 */
function describeCorrelation(input: ActivityCorrelationInput): string {
  const ref = input.entityRef
  if (!ref) return 'activity detected'
  switch (ref.kind) {
    case 'feature':
      return `writing in feature ${ref.id}`
    case 'quest':
      return `writing in quest ${ref.id}`
    case 'epic':
      return `updating epic ${ref.id}`
    default:
      return `activity in ${ref.id}`
  }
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

  /**
   * Creates a session: resolves `cwd`, sizes its scrollback ring from the
   * live SettingsStore value (R10), spawns the pty (`encoding:null`,
   * `xterm-256color`, R1), and wires the exit listener so "dies cleanly"
   * holds from the very first session onward -- kill and process-exit both
   * flip the record to `exited` with no fan-out/backpressure/state-heuristic
   * machinery required to exist yet (those land in later steps and layer
   * on top of this same `onData`/`onExit` wiring).
   */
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
  }): Promise<SessionInfo> {
    return this.spawnRecord({ ...args })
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
    // Settings read BEFORE spawning the pty (not raced against it) --
    // the ring must exist and be sized before the single `onData`
    // subscription below can ever fire, so no early output is ever
    // appended to a not-yet-sized ring.
    const settings = await this.deps.getSettings()
    const cwd = args.cwd ?? (await resolveDefaultCwd(settings.defaultCwd)) ?? homedir()
    const ring = new ScrollbackRing(settings.scrollbackRingSize)
    // Real OS-pty socket backpressure (RD R3) -- only ever driven by an
    // interactive view's flushed bytes/acks (wired via `onInteractiveFlush`
    // below); a passive tile's activity never reaches this tracker at all.
    const backpressure = new InteractiveBackpressureTracker({
      onPause: () => pty.pause(),
      onResume: () => pty.resume()
    })
    const sinkManager = new SessionSinkManager(id, {
      onInteractiveFlush: (viewId, byteLength) => backpressure.recordSent(viewId, byteLength),
      onDetach: (viewId) => backpressure.detachView(viewId),
      // Lets a view freeze its replay boundary at attach() time (RD R2, QC
      // W-1) -- the ring lives on this record, so the sink reaches it via
      // this callback rather than holding a ring reference directly.
      snapshotRing: () => ring.snapshot()
    })

    const info: SessionInfo = {
      id,
      agentType: args.agentType,
      attachment: args.attachment,
      cwd,
      spawnedAt: Date.now(),
      state: 'running',
      stagedCommand: args.stagedCommand,
      epicSlug: deriveEpicSlug(args.attachment),
      lastActivity: 'active',
      launchMetadata: args.launchMetadata,
      launchStartup: args.launchMetadata ? initialLaunchStartup(args.launchMetadata, Date.now()) : undefined
    }

    // The four-state machine (RD R5) -- reads raw recency off the same
    // single onData read the ring/sinks below consume (pre-fan-out, never
    // a view's own coalescing cadence). onTransition is the ONE place
    // info.state is written and session:state is broadcast -- including
    // the terminal 'exited' transition (pty.onExit below), which now goes
    // through this same path instead of its own inline bookkeeping.
    const stateDetector = new SessionStateDetector({
      getThresholds: async () => (await this.deps.getSettings()).waitingDetectionThresholds,
      onTransition: (state, meta) => {
        info.state = state
        sinkManager.broadcastState({ id, state, meta })
        // D:14 integration hook (see `SessionRegistryDeps.onSessionState`'s
        // own doc comment) -- fires alongside the renderer broadcast above,
        // never instead of it.
        this.deps.onSessionState?.(info, state, meta)
      }
    })

    // The coordinator uses this seam to revalidate cwd and Restart source
    // after every other awaited preflight operation. spawnSessionPty is the
    // very next operation, closing the prior TOCTOU window.
    const pty = await (async () => {
      try {
        await args.beforeSpawn?.()
        return spawnSessionPty({
          agentType: args.agentType,
          cwd,
          claudeArgs: settings.claudeArgs,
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

    // The single `pty.onData` subscription (R2's "exactly one reader per
    // pty", enforced by construction, never a second subscription added by
    // a later step): feeds the
    // state detector (R5), tracks the last-activity recency signal (R6 --
    // `lastActivity` itself is computed lazily at read time by
    // `computeLastActivity`, never cached here), appends to the ring
    // (R2/R10), and fans out to every attached view (R2/R9).
      onPtyDataBuffer(pty, (chunk) => {
        stateDetector.recordChunk(chunk)
        record.lastOutputAt = Date.now()
        ring.append(chunk)
        sinkManager.broadcastData(chunk)
      })

      pty.onExit(({ exitCode }) => {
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
      })
    } catch (error) {
      info.launchWarnings = [
        `The process was created, but session bookkeeping was incomplete: ${error instanceof Error ? error.message : String(error)}`
      ]
    }

    return { ...info, lastActivity: computeLastActivity(record) }
  }

  /**
   * Kill is terminate-then-remove: the roster drops the id on the resulting `session:removed` push. `terminate` returns
   * at once for an already-exited record, so killing one just removes it -- surfaces converge on "gone" even when the
   * process exits while a confirm dialog is open. A no-op for an unknown id.
   *
   * The SIGKILL escalation is load-bearing, not belt-and-braces: the wait resolves after its bound whether or not the
   * process died, and `remove` refuses a non-exited record, so anything that outlives SIGHUP (a TUI that traps the
   * signal) would otherwise reject this invoke with `remove`'s message, naming the wrong operation. It reaches the pty's
   * session leader only -- node-pty signals one pid, never the group -- so a child that has left the foreground process
   * group can still outlive it. Windows has no signals (node-pty's `kill(signal)` throws there), so it keeps the
   * SIGHUP-only path and reports the failure instead.
   */
  async kill(id: string): Promise<void> {
    await this.terminate(id, KILL_SIGHUP_GRACE_MS)
    const record = this.sessions.get(id)
    if (!record) return
    if (record.info.state !== 'exited' && process.platform !== 'win32') {
      await this.signalAndAwaitExit(record, 'SIGKILL')
    }
    if (record.info.state !== 'exited') {
      throw new Error(`sessions.kill failed: session ${id} did not report an exit after the termination signals`)
    }
    this.remove(id)
  }

  /**
   * Order is load-bearing: detach every view first (so no `session:data`/`session:state` for this id can follow), then
   * drop the record, then announce. Throws for a non-exited record (a rejected invoke); a silent no-op for an unknown
   * id, so a second window's stale Close after removal never errors.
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
   * Terminates the pty without removing its record; `kill` layers the removal on top, `killAll` deliberately does not.
   * Resolves once the record has actually flipped to `exited` (or the zombie fallback lapses), not when the signal is
   * dispatched: confirmQuit does `await killAll(); app.quit()`, and a still-alive record there would re-show the prompt.
   */
  private async terminate(id: string, graceMs = PTY_EXIT_GRACE_MS): Promise<void> {
    const record = this.sessions.get(id)
    if (!record) return
    if (record.info.state === 'exited') return
    await this.signalAndAwaitExit(record, undefined, graceMs)
  }

  /**
   * Sends one termination signal and waits, bounded, for the record's exit transition. Resolving is NOT proof the
   * process died: the zombie fallback deliberately lapses after `graceMs` so a pty that never delivers its exit event
   * cannot wedge quit forever (an un-quittable hang is strictly worse than a marginally-early quit), so a caller that
   * needs the process actually gone must re-check `record.info.state` afterwards. Omitting `signal` keeps node-pty's
   * default SIGHUP AND its cross-platform path -- `kill(signal)` throws on Windows.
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

  /**
   * Forwards input to the pty (RD R9), gated to interactive views ONLY
   * (locked D10) -- enforced HERE, at the registry, regardless of whether
   * a passive renderer honors `disableStdin`. Rejects (throws, which
   * `ipcMain.handle` turns into a rejected `invoke` promise) rather than
   * silently dropping the write, so a misbehaving passive caller gets an
   * observable error instead of silent keystroke loss. A no-op for an
   * unknown session id.
   */
  write(id: string, webContents: WebContents, data: string): void {
    const record = this.sessions.get(id)
    if (!record) return
    this.assertInteractive(record, webContents, 'sessions.write')
    record.pty.write(data)
  }

  /**
   * Resizes the pty (RD R9) -- ⚠ arg order pinned `(cols, rows)`; the
   * `{rows, cols}` -> `(cols, rows)` flip is the renderer adapter's job
   * (upstream of this call, not built by this UI-less feature), never
   * re-flipped here. Interactive/zoomed-view-only (locked D10), same
   * rejection discipline as `write`. A no-op for an unknown session id.
   */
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

  /** RD R10's "sessions alive?" signal -- any non-`exited` session. `main/index.ts`'s `before-quit` handler queries this directly (no IPC round-trip needed from main itself). */
  hasAliveSessions(): boolean {
    for (const record of this.sessions.values()) {
      if (record.info.state !== 'exited') return true
    }
    return false
  }

  /** R-A1: the count backing `hasAliveSessions()`'s boolean -- how many non-`exited` sessions are live right now, for the quit-confirm dialog's "N sessions running" message. */
  aliveSessionCount(): number {
    let count = 0
    for (const record of this.sessions.values()) {
      if (record.info.state !== 'exited') count += 1
    }
    return count
  }

  /**
   * The quit path: terminates every pty WITHOUT removing any record. It routes through `terminate`, never the public
   * `kill`, so quitting produces no removal cascade -- no pop-out closes and no `session:removed` broadcasts into windows
   * that are being torn down.
   */
  async killAll(): Promise<void> {
    await Promise.all(Array.from(this.sessions.keys()).map((id) => this.terminate(id)))
  }

  /** Enumerates every known session, most-recently-spawned last (Map insertion order == spawn order). A killed session is removed by `kill` itself; one that exited on its own stays listed (with `state:'exited'`) until `remove`/`kill` drops it. */
  async list(): Promise<SessionInfo[]> {
    return Array.from(this.sessions.values()).map((record) => ({
      ...record.info,
      lastActivity: computeLastActivity(record)
    }))
  }

  /**
   * Correlates a D:4 watcher event into a session's last-activity line
   * when it fires under that session's attached entity (RD R6). Wired
   * (by `main/index.ts`, in a later commit) as `WatcherService`'s
   * `onCorrelationInput` callback -- optional/lazy by construction: if
   * nothing ever calls this (D:4 hasn't registered, or simply hasn't
   * fired yet), every session's last-activity just stays on the pure
   * PTY-recency fallback, never a crash, never a blocked spawn. A no-op
   * when no session's attachment matches the event's resolved entity.
   */
  correlateActivity(input: ActivityCorrelationInput): void {
    const now = Date.now()
    for (const record of this.sessions.values()) {
      if (!matchesAttachment(record.info.attachment, input.entityRef)) continue
      record.lastCorrelatedAt = now
      record.lastCorrelatedLine = describeCorrelation(input)
    }
  }

  /**
   * The bounded scrollback ring's current contents for a session (RD
   * R2/R10) -- `sessions.getScrollback`'s backing (IPC wiring lands in a
   * later step). Empty array for an unknown id, never a throw. When
   * `webContents` is supplied (the IPC handler always passes `event.
   * sender`) and that view is mid-join, returns the ring snapshot frozen at
   * ITS `attach()` moment and flushes everything buffered since -- the
   * `attach()` -> `getScrollback()` sequence together is what makes
   * replay-then-live ordered and non-tearing (RD R2, QC W-1). A read
   * without a mid-join view (no `webContents`, an unattached sender, or a
   * replay already consumed) falls back to a fresh full-ring snapshot.
   */
  getScrollback(id: string, webContents?: WebContents): Uint8Array {
    const record = this.sessions.get(id)
    if (!record) return new Uint8Array(0)
    if (webContents) {
      const replay = record.sinkManager.consumeReplay(webContents.id)
      if (replay !== undefined) return replay
    }
    return record.ring.snapshot()
  }

  /** Registers a view against a session for `session:data`/`session:state` fan-out (RD R2; additive IPC channel -- see `SessionsApi.attach`'s doc comment). A no-op for an unknown session id (never a throw). */
  attachView(id: string, webContents: WebContents, role: SessionViewRole): void {
    this.sessions.get(id)?.sinkManager.attach(webContents, role)
  }

  /** Explicit view teardown (RD R2; additive -- `SessionsApi.detach`), in addition to the automatic cleanup `sinks.ts` wires on `webContents`'s own `'destroyed'` event. */
  detachView(id: string, webContents: WebContents): void {
    this.sessions.get(id)?.sinkManager.detach(webContents.id)
  }

  /** The D10 gate's data source: is this webContents attached to this session, and with which role? `undefined` (never authorized) for an unattached or unknown-session webContents. */
  getViewRole(id: string, webContents: WebContents): SessionViewRole | undefined {
    return this.sessions.get(id)?.sinkManager.getRole(webContents.id)
  }

  /**
   * Renderer -> main backpressure ack (RD R3) -- `session:ack(id, n)`. A
   * no-op for an unknown session or a webContents this tracker isn't
   * already accounting for (e.g. a passive view's ack, or a stale ack
   * after detach) -- `InteractiveBackpressureTracker.recordAck` itself
   * guards on that.
   */
  recordAck(id: string, webContents: WebContents, n: number): void {
    this.sessions.get(id)?.backpressure.recordAck(webContents.id, n)
  }
}
