import { app, ipcMain } from 'electron'
import { IPC_CHANNELS } from '../../shared/ipc'

export interface AppSessionService {
  killAll(): Promise<void>
}

export interface RegisterAppIpcHandlersDeps {
  sessionService: AppSessionService
}

/** `app.confirmQuit` kills every session, then quits again; `before-quit` then has nothing left to ask about. */
export function registerAppIpcHandlers(deps: RegisterAppIpcHandlersDeps): void {
  const { sessionService } = deps

  ipcMain.handle(IPC_CHANNELS.appConfirmQuit, async () => {
    await sessionService.killAll()
    app.quit()
  })
}
