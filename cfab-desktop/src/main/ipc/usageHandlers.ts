import { BrowserWindow, ipcMain } from 'electron'
import { IPC_CHANNELS } from '../../shared/ipc'
import type { UsageView } from '../../shared/usage'

export interface UsageService {
  view(): UsageView
  refresh(): Promise<UsageView>
}

export function registerUsageIpcHandlers({ usage }: { usage: UsageService }): void {
  ipcMain.handle(IPC_CHANNELS.usageGet, () => usage.view())
  ipcMain.handle(IPC_CHANNELS.usageRefresh, () => usage.refresh())
}

export function broadcastUsageChanged(view: UsageView): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    win.webContents.send('usage:changed', view)
  }
}
