import { ipcMain, BrowserWindow } from 'electron'
import { IPC_CHANNELS, type CfabEventPayload, type NotificationRecord } from '../../shared/ipc'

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

export function broadcastNotificationFired(record: NotificationRecord): void {
  broadcast('notification:fired', record)
}

export function broadcastNotificationCleared(id: string): void {
  broadcast('notification:cleared', { id })
}

function broadcast<Channel extends 'notification:fired' | 'notification:cleared'>(channel: Channel, payload: CfabEventPayload<Channel>): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    try {
      win.webContents.send(channel, payload)
    } catch {
      // A bad window must never crash the service.
    }
  }
}
