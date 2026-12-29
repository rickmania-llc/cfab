// `event.sender` is passed to every channel that works per view (write, resize, attach, ack, scrollback).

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
  CfabEventChannel,
  PixelSize,
  SessionAttached,
  SessionInfo,
  SessionLaunchStatePayload,
  SessionRemovedPayload,
  SessionSpawnArgs,
  SessionStatePayload,
  SessionViewArgs,
  ReplayPiece,
  SessionViewRole,
  BotAnswer,
  BotsPageNotes,
  EarlierBots,
  WorkRef,
  EndFacts,
  EndResult,
  ReopenResult,
  TerminalFacts,
  TouchedFiles,
  ViewSeen
} from '../../shared/ipc'

export interface SessionService {
  spawn(args: SessionSpawnArgs): Promise<SessionInfo>
  list(): Promise<SessionInfo[]>
  listEnded(): Promise<SessionInfo[]>
  write(id: string, webContents: Electron.WebContents, data: string): void
  resize(id: string, webContents: Electron.WebContents, cols: number, rows: number, px?: PixelSize, key?: string): void
  show(id: string, webContents: Electron.WebContents, key: string, seen: ViewSeen): void
  focus(id: string, webContents: Electron.WebContents, isFocused: boolean): void
  takeControl(id: string, webContents: Electron.WebContents): void
  setFacts(facts: TerminalFacts): void
  endFacts(ids: string[]): Promise<EndFacts[]>
  end(ids: string[]): Promise<EndResult[]>
  reopen(ids: string[], view?: SessionViewArgs): Promise<ReopenResult[]>
  rename(id: string, name: string | null): Promise<string | null>
  dismiss(ids: string[]): Promise<void>
  rest(id: string): Promise<void>
  answer(id: string, requestId: string, answer: BotAnswer): Promise<string | null>
  reply(id: string, text: string): Promise<string | null>
  files(id: string): Promise<TouchedFiles | null>
  indexShown(id: string): void | Promise<void>
  relink(id: string, work: WorkRef | null): Promise<string | null>
  earlier(work: WorkRef, page?: number): Promise<EarlierBots>
  handOver(oldId: string, newId: string): Promise<string | null>
  pageNotes(): BotsPageNotes
  memory(): Promise<Record<string, number>>
  remove(id: string): void | Promise<void>
  getScrollback(id: string, webContents: Electron.WebContents): ReplayPiece[]
  attachView(id: string, webContents: Electron.WebContents, role: SessionViewRole, view?: SessionViewArgs): SessionAttached
  detachView(id: string, webContents: Electron.WebContents, key?: string): void
  recordAck(id: string, webContents: Electron.WebContents, n: number): void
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
 * Sends `session:state` to windows with no view attached (status dots, counts); attached ones get it from the
 * session's sink and would handle an exit twice. Attaching just to watch state would not do: a view also
 * receives data, and one that never takes its replay queues every chunk without limit.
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
      // A bad window must never break delivery for every other window.
    }
  }
}

function toEveryWindow(channel: CfabEventChannel, payload?: unknown): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    try {
      win.webContents.send(channel, payload)
    } catch {
      // A bad window must never break delivery for every other window.
    }
  }
}

/** To every window: by the time this fires, no view is attached to the session. */
export function broadcastSessionRemoved(payload: SessionRemovedPayload): void {
  toEveryWindow('session:removed', payload)
}

export function broadcastSessionLaunchState(payload: SessionLaunchStatePayload): void {
  toEveryWindow('session:launch-state', payload)
}

export function broadcastSessionsChanged(): void {
  toEveryWindow('sessions:changed')
}

/** What Crew shows besides the bots may have changed. */
export function broadcastCrewChanged(): void {
  toEveryWindow('crew:changed')
}

/** `write` and `resize` throw for a view that is not interactive, which rejects the renderer's `invoke`. */
export function registerSessionIpcHandlers(deps: RegisterSessionIpcHandlersDeps): void {
  const { sessionService, agentLaunchService } = deps
  const launchOwners = new WeakSet<Electron.WebContents>()

  // A new session is announced at once: the state detector reports nothing until the first change, and until
  // then its view would not know what the session is. No view can be attached yet, so none gets it twice.
  ipcMain.handle(IPC_CHANNELS.sessionsSpawn, async (_event, args: SessionSpawnArgs) => {
    if (args.agentType !== 'shell') throw new Error('New agent sessions require agentLaunch.prepare/commit')
    const info = await sessionService.spawn(args)
    broadcastSessionStateToUnattachedViews({ id: info.id, state: info.state }, () => false)
    return info
  })

  ipcMain.handle(IPC_CHANNELS.sessionsList, () => sessionService.list())
  ipcMain.handle(IPC_CHANNELS.sessionsListEnded, () => sessionService.listEnded())

  ipcMain.handle(IPC_CHANNELS.sessionsWrite, (event: IpcMainInvokeEvent, id: string, data: string) =>
    sessionService.write(id, event.sender, data)
  )

  ipcMain.handle(
    IPC_CHANNELS.sessionsResize,
    (event: IpcMainInvokeEvent, id: string, cols: number, rows: number, px?: PixelSize, key?: string) =>
      sessionService.resize(id, event.sender, cols, rows, px, key)
  )

  ipcMain.handle(IPC_CHANNELS.sessionsShow, (event: IpcMainInvokeEvent, id: string, key: string, seen: ViewSeen) =>
    sessionService.show(id, event.sender, key, seen)
  )

  ipcMain.handle(IPC_CHANNELS.sessionsFocus, (event: IpcMainInvokeEvent, id: string, isFocused: boolean) =>
    sessionService.focus(id, event.sender, isFocused)
  )

  ipcMain.handle(IPC_CHANNELS.sessionsTakeControl, (event: IpcMainInvokeEvent, id: string) =>
    sessionService.takeControl(id, event.sender)
  )

  ipcMain.handle(IPC_CHANNELS.sessionsSetFacts, (_event, facts: TerminalFacts) => sessionService.setFacts(facts))

  ipcMain.handle(IPC_CHANNELS.sessionsEndFacts, (_event, ids: string[]) => sessionService.endFacts(ids))
  ipcMain.handle(IPC_CHANNELS.sessionsEnd, async (_event, ids: string[]) => {
    const results = await sessionService.end(ids)
    for (const { id, reason } of results) if (reason === null) agentLaunchService.markSessionRemoved(id)
    return results
  })
  ipcMain.handle(IPC_CHANNELS.sessionsReopen, (_event, ids: string[], view?: SessionViewArgs) => sessionService.reopen(ids, view))
  ipcMain.handle(IPC_CHANNELS.sessionsRename, (_event, id: string, name: string | null) => sessionService.rename(id, name))
  ipcMain.handle(IPC_CHANNELS.sessionsDismiss, (_event, ids: string[]) => sessionService.dismiss(ids))
  ipcMain.handle(IPC_CHANNELS.sessionsRest, (_event, id: string) => sessionService.rest(id))
  ipcMain.handle(IPC_CHANNELS.sessionsAnswer, (_event, id: string, requestId: string, answer: BotAnswer) =>
    sessionService.answer(id, requestId, answer)
  )
  ipcMain.handle(IPC_CHANNELS.sessionsReply, (_event, id: string, text: string) => sessionService.reply(id, text))
  ipcMain.handle(IPC_CHANNELS.sessionsFiles, (_event, id: string) => sessionService.files(id))
  ipcMain.handle(IPC_CHANNELS.sessionsIndexShown, (_event, id: string) => sessionService.indexShown(id))
  ipcMain.handle(IPC_CHANNELS.sessionsRelink, (_event, id: string, work: WorkRef | null) => sessionService.relink(id, work))
  ipcMain.handle(IPC_CHANNELS.sessionsEarlier, (_event, work: WorkRef, page?: number) => sessionService.earlier(work, page))
  ipcMain.handle(IPC_CHANNELS.sessionsHandOver, (_event, oldId: string, newId: string) => sessionService.handOver(oldId, newId))
  ipcMain.handle(IPC_CHANNELS.sessionsPageNotes, () => sessionService.pageNotes())
  ipcMain.handle(IPC_CHANNELS.sessionsMemory, () => sessionService.memory())

  ipcMain.handle(IPC_CHANNELS.sessionsRemove, async (_event, id: string) => {
    await sessionService.remove(id)
    agentLaunchService.markSessionRemoved(id)
  })

  ipcMain.handle(IPC_CHANNELS.sessionsGetScrollback, (event: IpcMainInvokeEvent, id: string) =>
    sessionService.getScrollback(id, event.sender)
  )

  ipcMain.handle(
    IPC_CHANNELS.sessionsAttach,
    (event: IpcMainInvokeEvent, id: string, role: SessionViewRole, view?: SessionViewArgs) =>
      sessionService.attachView(id, event.sender, role, view)
  )

  ipcMain.handle(IPC_CHANNELS.sessionsDetach, (event: IpcMainInvokeEvent, id: string, key?: string) =>
    sessionService.detachView(id, event.sender, key)
  )

  ipcMain.handle(IPC_CHANNELS.sessionAck, (event: IpcMainInvokeEvent, id: string, n: number) =>
    sessionService.recordAck(id, event.sender, n)
  )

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
