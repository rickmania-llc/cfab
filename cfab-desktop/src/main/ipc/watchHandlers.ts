import { ipcMain, type IpcMainInvokeEvent } from 'electron'
import { IPC_CHANNELS, type SourceSubscribeOptions } from '../../shared/ipc'
import type { WatcherStatus } from '../../shared/types/topics'

// Structural interface (mirrors D:2's `registerHandlers.ts` / D:3's
// `storeHandlers.ts` pattern) rather than a concrete `WatcherService`
// import -- this module only ever reaches for the four methods the
// `watch.*` channels back.
export interface WatchService {
  subscribe(topic: string, webContents: Electron.WebContents, opts?: SourceSubscribeOptions): string
  unsubscribe(subscriptionId: string): void
  status(): WatcherStatus
  refresh(): void
}

// Only well-typed options cross from the renderer; anything else is dropped.
function sanitizeOptions(opts: unknown): SourceSubscribeOptions | undefined {
  if (typeof opts !== 'object' || opts === null) return undefined
  const raw = opts as Record<string, unknown>
  const clean: SourceSubscribeOptions = {}
  if (typeof raw.root === 'string') clean.root = raw.root
  if (typeof raw.holdAfterTerminal === 'boolean') clean.holdAfterTerminal = raw.holdAfterTerminal
  return clean
}

export interface RegisterWatchIpcHandlersDeps {
  watcherService: WatchService
}

/**
 * Registers `ipcMain.handle` for the four `watch.*` channels (RD R4/R8),
 * typed against the single-sourced `src/shared/ipc.ts` schema. Called from
 * `registerIpcHandlers` (`registerHandlers.ts`), alongside `settings.*`/
 * `windows.*`/`store.*`.
 */
export function registerWatchIpcHandlers(deps: RegisterWatchIpcHandlersDeps): void {
  const { watcherService } = deps

  ipcMain.handle(
    IPC_CHANNELS.watchSubscribe,
    (event: IpcMainInvokeEvent, topic: string, opts?: SourceSubscribeOptions) =>
      watcherService.subscribe(topic, event.sender, sanitizeOptions(opts))
  )

  ipcMain.handle(IPC_CHANNELS.watchUnsubscribe, (_event, subscriptionId: string) =>
    watcherService.unsubscribe(subscriptionId)
  )

  ipcMain.handle(IPC_CHANNELS.watchStatus, () => watcherService.status())

  ipcMain.handle(IPC_CHANNELS.watchRefresh, () => watcherService.refresh())
}
