import { ipcMain, BrowserWindow } from 'electron'
import { IPC_CHANNELS, type NotificationRecord } from '../../shared/ipc'

export interface NotificationService {
  list(): NotificationRecord[]
  markSeen(): void
}

export interface RegisterNotificationIpcHandlersDeps {
  notificationService: NotificationService
}

export function registerNotificationIpcHandlers(deps: RegisterNotificationIpcHandlersDeps): void {
  const { notificationService } = deps

  ipcMain.handle(IPC_CHANNELS.notificationsList, () => notificationService.list())
  ipcMain.handle(IPC_CHANNELS.notificationsMarkSeen, () => notificationService.markSeen())
}

/** Sends `notification:fired` to every window. */
export function broadcastNotificationFired(record: NotificationRecord): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    try {
      win.webContents.send('notification:fired', record)
    } catch {
      // A bad window must never crash the service.
    }
  }
}
