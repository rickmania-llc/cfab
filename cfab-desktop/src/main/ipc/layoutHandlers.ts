import { ipcMain } from 'electron'
import { IPC_CHANNELS, type WorkbenchSessionState } from '../../shared/ipc'

export interface LayoutService {
  save(name: string, state: WorkbenchSessionState): Promise<void>
  load(name: string): Promise<WorkbenchSessionState>
}

export interface RegisterLayoutIpcHandlersDeps {
  layoutService: LayoutService
}

export function registerLayoutIpcHandlers(deps: RegisterLayoutIpcHandlersDeps): void {
  const { layoutService } = deps

  ipcMain.handle(IPC_CHANNELS.layoutSave, (_event, name: string, state: WorkbenchSessionState) =>
    layoutService.save(name, state)
  )
  ipcMain.handle(IPC_CHANNELS.layoutLoad, (_event, name: string) => layoutService.load(name))
}
