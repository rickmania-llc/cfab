// The ipcMain.handle wiring for the sessions.* invoke surface + the
// session:ack renderer->main ack (RD d6-session-core R9, deferred half).
// Mirrors D:3's storeHandlers.ts / D:4's watchHandlers.ts / D:5's
// cliHandlers.ts pattern exactly: a structural service interface (never a
// concrete SessionRegistry import) plus a register function called from
// registerIpcHandlers (registerHandlers.ts).
//
// event.sender is threaded through to every channel that needs a view's
// webContents identity (write/resize's D10 gate, attach/detach/ack/
// getScrollback's per-view bookkeeping) -- the same convention
// watchHandlers.ts already established for watch.subscribe.

import { BrowserWindow, ipcMain, type IpcMainInvokeEvent } from 'electron'
import { IPC_CHANNELS } from '../../shared/ipc'
import type {
  AgentCapabilityResponse,
  AgentLaunchCommitArgs,
  AgentLaunchCommitResult,
  AgentLaunchPreparation,
  AgentLaunchPrepareArgs,
  AgentLaunchRequestResult,
  CapabilityScope,
  SessionInfo,
  SessionLaunchStatePayload,
  SessionRemovedPayload,
  SessionSpawnArgs,
  SessionStatePayload,
  SessionViewRole
} from '../../shared/ipc'

// Structural interface (mirrors D:3/D:4/D:5's own `registerHandlers.ts`
// pattern) rather than a concrete `SessionRegistry` import -- this module
// only ever reaches for the methods the `sessions.*`/`session:ack`
// channels back.
export interface SessionService {
  spawn(args: SessionSpawnArgs): Promise<SessionInfo>
  list(): Promise<SessionInfo[]>
  write(id: string, webContents: Electron.WebContents, data: string): void
  resize(id: string, webContents: Electron.WebContents, cols: number, rows: number): void
  kill(id: string): Promise<void>
  remove(id: string): void | Promise<void>
  getScrollback(id: string, webContents: Electron.WebContents): Uint8Array
  attachView(id: string, webContents: Electron.WebContents, role: SessionViewRole): void
  detachView(id: string, webContents: Electron.WebContents): void
  recordAck(id: string, webContents: Electron.WebContents, n: number): void
  killAll(): Promise<void>
}

export interface RegisterSessionIpcHandlersDeps {
  sessionService: SessionService
  agentLaunchService: AgentLaunchService
}

export interface AgentLaunchService {
  prepare(ownerId: number, args: AgentLaunchPrepareArgs): Promise<AgentLaunchPreparation>
  capabilitiesFor(ownerId: number, args: { scope: CapabilityScope; client: import('../../shared/ipc').AgentClient; refresh?: boolean }): Promise<AgentCapabilityResponse>
  commit(ownerId: number, args: AgentLaunchCommitArgs): Promise<AgentLaunchCommitResult<SessionInfo>>
  result(ownerId: number, launchRequestId: string): AgentLaunchRequestResult<SessionInfo>
  cancel(ownerId: number, launchRequestId: string): boolean
  cancelOwner(ownerId: number): void
  markSessionRemoved(sessionId: string): void
  retryDefaultsSave(ownerId: number, args: { launchRequestId: string; expectedSettingsRevision: number }): Promise<{ status: 'saved'; settingsRevision: number }>
}

/**
 * Delivers a `session:state` transition to every window that the
 * per-session sink fan-out did NOT already reach (D:17 triage, QC C-1).
 *
 * `SessionSinkManager.broadcastState` is per-session and pushes only to
 * views that called `sessions.attach` for THAT session -- which was
 * complete only while the retired `TerminalPanel` kept a `TerminalView`
 * mounted for every open session. The D:17 topology mounts exactly one
 * `TerminalView` (the drawer's), and none at all while the drawer is
 * minimized -- the default, deliberately non-persisted launch state. Every
 * session-status surface that reads the signal without owning a terminal
 * (the RightRail dots, `ActivityRail`'s Agents badge, `AgentsNavigator`'s
 * transition timestamps, `StatusBar`'s session count) therefore received
 * nothing at all.
 *
 * This closes that hole at the delivery layer rather than by keeping views
 * artificially attached: attaching a view purely to observe state would
 * also enrol it in `broadcastData` fan-out, and a view that never consumes
 * its replay boundary queues every pty chunk in `pending` forever (the
 * `replayPending` branch precedes the passive-degrade check in
 * `sinks.ts:broadcastData`) -- an unbounded main-process leak.
 *
 * `alreadyDelivered` is how exactly-once is preserved: the caller reports
 * whether a webContents is attached to this session, and attached views are
 * skipped because the sink already pushed to them. Without it, a
 * `TerminalView` would print its "Process exited" line and fire `onExited`
 * twice.
 *
 * NOT a new IPC channel and not a preload widening: `session:state` is the
 * existing D:6 push event, already in `EVENT_CHANNELS` and already consumed
 * by every surface here. The broadcast shape mirrors this module's
 * siblings -- `cliHandlers.ts`'s `broadcastCliProgress` and
 * `notificationHandlers.ts`'s `broadcastNotificationFired`, including their
 * destroyed-window and try/catch defenses. `src/main/sessions/` is
 * untouched, as RD d17 R5 requires.
 */
export function broadcastSessionStateToUnattachedViews(
  payload: SessionStatePayload,
  alreadyDelivered: (webContents: Electron.WebContents) => boolean
): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    if (alreadyDelivered(win.webContents)) continue
    try {
      win.webContents.send('session:state', payload)
    } catch {
      // A bad window must never break delivery for every other window
      // (mirrors D:4/D:5's own broadcast defense).
    }
  }
}

/**
 * Announces a removal to every window. Unconditional, unlike the state broadcast above: removal runs `detachAll` first,
 * so by the time this fires no view is attached and there is nothing to skip. Same destroyed-window and try/catch
 * defenses as this module's siblings.
 */
export function broadcastSessionRemoved(payload: SessionRemovedPayload): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    try {
      win.webContents.send('session:removed', payload)
    } catch {
      // A bad window must never break delivery for every other window.
    }
  }
}

export function broadcastSessionLaunchState(payload: SessionLaunchStatePayload): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    try {
      win.webContents.send('session:launch-state', payload)
    } catch {
      // A closing window must not prevent other views receiving the projection.
    }
  }
}

/**
 * Registers `ipcMain.handle` for every `sessions.*` channel + the
 * `session:ack` ack (RD R9), typed against the single-sourced
 * `src/shared/ipc.ts` schema. Called from `registerIpcHandlers`
 * (`registerHandlers.ts`), alongside `settings.*`/`windows.*`/`store.*`/
 * `watch.*`/`cli.*`. `write`/`resize` may throw synchronously (the D10
 * rejection, `SessionRegistry.assertInteractive`) -- `ipcMain.handle`
 * turns a thrown error into a rejected `invoke` promise on the renderer
 * side, which is the intended "rejected" behavior (not a silent no-op).
 */
export function registerSessionIpcHandlers(deps: RegisterSessionIpcHandlersDeps): void {
  const { sessionService, agentLaunchService } = deps
  const launchOwners = new WeakSet<Electron.WebContents>()

  // Announces the brand-new session on the same `session:state` push every
  // status surface already listens to (D:17 triage, QC C-1 second half).
  // `SessionRegistry.spawn` starts a record at `'running'` and
  // `SessionStateDetector`'s own initial state is `'running'` too, so the
  // detector emits NOTHING until the first real transition (~`idleMs`,
  // default 500ms). The retired `TerminalPanel` papered over that by keying
  // `useSessionInfos` off its open-id list and refetching immediately; the
  // drawer has no such trigger, so for that window it rendered the raw
  // session UUID with no agent glyph and -- because its `{session && ...}`
  // guard was falsy -- swallowed the "press Enter to run" staged-command
  // hint at exactly the moment a staged spawn needs it.
  //
  // Unconditional delivery is correct here: no view can be attached to an
  // id the renderer has not received yet, so there is no double-delivery to
  // suppress. Consumers re-read `sessions.list()` on the event, so a
  // transition landing in the same tick is picked up from the registry
  // rather than from this payload.
  ipcMain.handle(IPC_CHANNELS.sessionsSpawn, async (_event, args: SessionSpawnArgs) => {
    if (args.agentType !== 'shell') throw new Error('New agent sessions require agentLaunch.prepare/commit')
    const info = await sessionService.spawn(args)
    broadcastSessionStateToUnattachedViews({ id: info.id, state: info.state }, () => false)
    return info
  })

  ipcMain.handle(IPC_CHANNELS.sessionsList, () => sessionService.list())

  ipcMain.handle(IPC_CHANNELS.sessionsWrite, (event: IpcMainInvokeEvent, id: string, data: string) =>
    sessionService.write(id, event.sender, data)
  )

  ipcMain.handle(
    IPC_CHANNELS.sessionsResize,
    (event: IpcMainInvokeEvent, id: string, cols: number, rows: number) =>
      sessionService.resize(id, event.sender, cols, rows)
  )

  ipcMain.handle(IPC_CHANNELS.sessionsKill, async (_event, id: string) => {
    await sessionService.kill(id)
    agentLaunchService.markSessionRemoved(id)
  })

  ipcMain.handle(IPC_CHANNELS.sessionsRemove, async (_event, id: string) => {
    await sessionService.remove(id)
    agentLaunchService.markSessionRemoved(id)
  })

  ipcMain.handle(IPC_CHANNELS.sessionsGetScrollback, (event: IpcMainInvokeEvent, id: string) =>
    sessionService.getScrollback(id, event.sender)
  )

  ipcMain.handle(
    IPC_CHANNELS.sessionsAttach,
    (event: IpcMainInvokeEvent, id: string, role: SessionViewRole) =>
      sessionService.attachView(id, event.sender, role)
  )

  ipcMain.handle(IPC_CHANNELS.sessionsDetach, (event: IpcMainInvokeEvent, id: string) =>
    sessionService.detachView(id, event.sender)
  )

  ipcMain.handle(IPC_CHANNELS.sessionAck, (event: IpcMainInvokeEvent, id: string, n: number) =>
    sessionService.recordAck(id, event.sender, n)
  )

  ipcMain.handle(IPC_CHANNELS.sessionsKillAll, () => sessionService.killAll())

  ipcMain.handle(IPC_CHANNELS.agentLaunchPrepare, (event: IpcMainInvokeEvent, args: AgentLaunchPrepareArgs) => {
    if (!launchOwners.has(event.sender)) {
      launchOwners.add(event.sender)
      const ownerId = event.sender.id
      event.sender.once('destroyed', () => agentLaunchService.cancelOwner(ownerId))
    }
    return agentLaunchService.prepare(event.sender.id, args)
  })
  ipcMain.handle(IPC_CHANNELS.agentLaunchCapabilities, (event: IpcMainInvokeEvent, args: { scope: CapabilityScope; client: import('../../shared/ipc').AgentClient; refresh?: boolean }) =>
    agentLaunchService.capabilitiesFor(event.sender.id, args)
  )
  ipcMain.handle(IPC_CHANNELS.agentLaunchCommit, async (event: IpcMainInvokeEvent, args: AgentLaunchCommitArgs) => {
    const result = await agentLaunchService.commit(event.sender.id, args)
    if (result.kind === 'created') {
      broadcastSessionStateToUnattachedViews({ id: result.session.id, state: result.session.state }, () => false)
    }
    return result
  })
  ipcMain.handle(IPC_CHANNELS.agentLaunchResult, (event: IpcMainInvokeEvent, launchRequestId: string) =>
    agentLaunchService.result(event.sender.id, launchRequestId)
  )
  ipcMain.handle(IPC_CHANNELS.agentLaunchCancel, (event: IpcMainInvokeEvent, launchRequestId: string) =>
    agentLaunchService.cancel(event.sender.id, launchRequestId)
  )
  ipcMain.handle(IPC_CHANNELS.agentLaunchRetryDefaultsSave, (event: IpcMainInvokeEvent, args: { launchRequestId: string; expectedSettingsRevision: number }) =>
    agentLaunchService.retryDefaultsSave(event.sender.id, args)
  )
}
