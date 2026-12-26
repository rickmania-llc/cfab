// The `system.*` invoke surface and the `system:changed` broadcast, backed by SetupService.

import { BrowserWindow, ipcMain } from 'electron'
import { IPC_CHANNELS } from '../../shared/ipc'
import type { RunSetupOptions, RunSetupResult, SystemInfo } from '../../shared/types/system'

export interface SystemService {
  getInfo(): SystemInfo
  recheck(): Promise<SystemInfo>
  runSetup(options?: RunSetupOptions): Promise<RunSetupResult>
}

export interface RegisterSystemIpcHandlersDeps {
  systemService: SystemService
}

export function registerSystemIpcHandlers(deps: RegisterSystemIpcHandlersDeps): void {
  const { systemService } = deps
  ipcMain.handle(IPC_CHANNELS.systemGetInfo, () => systemService.getInfo())
  ipcMain.handle(IPC_CHANNELS.systemRecheck, () => systemService.recheck())
  // The renderer can start setup only here, so the in-flight rule always applies.
  ipcMain.handle(IPC_CHANNELS.systemRunSetup, (_event, options?: RunSetupOptions) =>
    systemService.runSetup({ allowInFlight: options?.allowInFlight === true })
  )
}

export function broadcastSystemChanged(info: SystemInfo): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    try {
      win.webContents.send('system:changed', info)
    } catch {
      // A closing window must not stop the others from hearing about it.
    }
  }
}
