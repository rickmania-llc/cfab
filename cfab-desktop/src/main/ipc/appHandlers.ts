// The ipcMain.handle wiring for the `app.*` invoke surface (R-A1,
// d16-desktop-punch-list). Mirrors `notificationHandlers.ts`'s structural
// interface + register function + tiny broadcast-helper pattern: a
// structural `AppSessionService` (never a concrete `SessionRegistry`
// import) plus `registerAppIpcHandlers`, called from `registerIpcHandlers`
// (`registerHandlers.ts`).

import { app, ipcMain } from 'electron'
import { IPC_CHANNELS } from '../../shared/ipc'

// Structural interface -- this module only ever reaches for `killAll`,
// already exposed on `SessionService` (`sessionHandlers.ts`).
export interface AppSessionService {
  killAll(): Promise<void>
}

export interface RegisterAppIpcHandlersDeps {
  sessionService: AppSessionService
}

/**
 * Registers `ipcMain.handle` for `app.confirmQuit` (R-A1): kills every
 * live session, then re-issues `app.quit()`. By the time this second
 * `app.quit()` fires, `SessionRegistry.hasAliveSessions()` is false (every
 * session was just killed), so `main/index.ts`'s `before-quit` handler lets
 * it proceed instead of `preventDefault()`-ing again.
 */
export function registerAppIpcHandlers(deps: RegisterAppIpcHandlersDeps): void {
  const { sessionService } = deps

  ipcMain.handle(IPC_CHANNELS.appConfirmQuit, async () => {
    await sessionService.killAll()
    app.quit()
  })
}
