import { ipcMain } from 'electron'
import { IPC_CHANNELS } from '../../shared/ipc'

export interface QuitService {
  confirmed(): Promise<void>
  cancelled(): void
}

/** The two answers to `quit:requested`. */
export function registerAppIpcHandlers({ quitting }: { quitting: QuitService }): void {
  ipcMain.handle(IPC_CHANNELS.appConfirmQuit, () => quitting.confirmed())
  ipcMain.handle(IPC_CHANNELS.appCancelQuit, () => quitting.cancelled())
}
