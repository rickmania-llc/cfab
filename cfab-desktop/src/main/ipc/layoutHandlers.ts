import { ipcMain } from 'electron'
import { IPC_CHANNELS, type WorkbenchSessionState } from '../../shared/ipc'

// Structural interface (mirrors D:2's `registerHandlers.ts` / D:3's
// `storeHandlers.ts` / D:4's `watchHandlers.ts` / D:5's `cliHandlers.ts` /
// D:6's `sessionHandlers.ts` pattern) rather than a concrete `LayoutStore`
// import -- this module only ever reaches for the two methods the
// `layout.*` channels back.
export interface LayoutService {
  save(name: string, state: WorkbenchSessionState): Promise<void>
  load(name: string): Promise<WorkbenchSessionState>
}

export interface RegisterLayoutIpcHandlersDeps {
  layoutService: LayoutService
}

/**
 * Registers `ipcMain.handle` for the two `layout.*` channels (RD
 * d7-workbench-shell R5), typed against the single-sourced
 * `src/shared/ipc.ts` schema. Called from `registerIpcHandlers`
 * (`registerHandlers.ts`), alongside every other feature's handlers.
 */
export function registerLayoutIpcHandlers(deps: RegisterLayoutIpcHandlersDeps): void {
  const { layoutService } = deps

  ipcMain.handle(IPC_CHANNELS.layoutSave, (_event, name: string, state: WorkbenchSessionState) =>
    layoutService.save(name, state)
  )
  ipcMain.handle(IPC_CHANNELS.layoutLoad, (_event, name: string) => layoutService.load(name))
}
