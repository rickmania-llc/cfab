import { ipcMain } from 'electron'
import { IPC_CHANNELS, type SessionSetupApi } from '../../shared/ipc'

export function registerSessionSetupIpcHandlers({ sessionSetup }: { sessionSetup: SessionSetupApi }): void {
  ipcMain.handle(IPC_CHANNELS.sessionSetupGet, () => sessionSetup.get())
  ipcMain.handle(IPC_CHANNELS.sessionSetupTurnOn, () => sessionSetup.turnOn())
  ipcMain.handle(IPC_CHANNELS.sessionSetupTurnOff, () => sessionSetup.turnOff())
  ipcMain.handle(IPC_CHANNELS.sessionSetupSetLeaveKey, (_event, key: string) => sessionSetup.setLeaveKey(key))
}
