import { ipcMain, BrowserWindow } from 'electron'
import { IPC_CHANNELS, type NotificationRecord } from '../../shared/ipc'

// Structural interface (mirrors D:2's `registerHandlers.ts` / D:5's
// `cliHandlers.ts` / D:7's `layoutHandlers.ts` pattern) rather than a
// concrete `NotificationService` import -- this module only ever reaches
// for the two methods the `notifications.*` channels back.
export interface NotificationService {
  list(): NotificationRecord[]
  markSeen(): void
}

export interface RegisterNotificationIpcHandlersDeps {
  notificationService: NotificationService
}

/**
 * Registers `ipcMain.handle` for the two `notifications.*` channels (RD
 * d14-ambient-layer R3), typed against the single-sourced `src/shared/
 * ipc.ts` schema. Called from `registerIpcHandlers` (`registerHandlers.ts`),
 * alongside every other feature's handlers.
 */
export function registerNotificationIpcHandlers(deps: RegisterNotificationIpcHandlersDeps): void {
  const { notificationService } = deps

  ipcMain.handle(IPC_CHANNELS.notificationsList, () => notificationService.list())
  ipcMain.handle(IPC_CHANNELS.notificationsMarkSeen, () => notificationService.markSeen())
}

/**
 * Broadcasts `notification:fired` to every live renderer (RD R3's "live
 * update on notification:fired"). Mirrors `cliHandlers.ts`'s own
 * `broadcastCliProgress` precedent independently rather than reaching into
 * D:4's private `SubscriptionRegistry` -- each feature owns its own tiny
 * broadcast, converging on the same `webContents.send` primitive.
 * `main/index.ts` wires this as `NotificationService.onRecordFired`'s
 * listener.
 */
export function broadcastNotificationFired(record: NotificationRecord): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    try {
      win.webContents.send('notification:fired', record)
    } catch {
      // A bad window must never crash the service (mirrors D:4/D:5's own broadcast defense).
    }
  }
}
