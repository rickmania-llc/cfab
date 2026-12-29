import { ipcMain } from 'electron'
import { IPC_CHANNELS, type BotsApi } from '../../shared/ipc'

export function registerBotsIpcHandlers(bots: BotsApi): void {
  ipcMain.handle(IPC_CHANNELS.botsRunsToReview, () => bots.runsToReview())
  ipcMain.handle(IPC_CHANNELS.botsDismissRun, (_event, runId: string) => bots.dismissRun(runId))
  ipcMain.handle(IPC_CHANNELS.botsSinceLast, () => bots.sinceLast())
  ipcMain.handle(IPC_CHANNELS.botsClearSince, () => bots.clearSince())
}
