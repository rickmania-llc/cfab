import { ipcMain, BrowserWindow, dialog, type OpenDialogOptions, type SaveDialogOptions } from 'electron'
import { stat } from 'node:fs/promises'
import { IPC_CHANNELS, type CliProgressPayload } from '../../shared/ipc'
import type {
  BranchInfo,
  CliMutateArgsMap,
  CliMutateVerb,
  CliQueryOpts,
  CliResult,
  ConfigShowResult,
  PickDirectoryOptions,
  PickFileOptions,
  QueryResult,
  VerbCapabilityMap
} from '../../shared/types/cli'

export interface CliService {
  mutate<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): Promise<CliResult>
  query(q: string, opts?: CliQueryOpts): Promise<QueryResult>
  listBranches(): Promise<BranchInfo[]>
  capabilities(): Promise<VerbCapabilityMap>
  configShow(): Promise<ConfigShowResult>
  configSetRoots(roots: string[]): Promise<CliResult>
  configSetOverride(projectId: string, path: string): Promise<CliResult>
}

export interface RegisterCliIpcHandlersDeps {
  cliService: CliService
}

/** A handler only returns the service's result: the UI updates after a write through the watcher's events. */
export function registerCliIpcHandlers(deps: RegisterCliIpcHandlersDeps): void {
  const { cliService } = deps

  ipcMain.handle(IPC_CHANNELS.cliMutate, (_event, verb: CliMutateVerb, args: unknown) =>
    cliService.mutate(verb, args as CliMutateArgsMap[typeof verb])
  )

  ipcMain.handle(IPC_CHANNELS.cliQuery, (_event, q: string, opts?: CliQueryOpts) => cliService.query(q, opts))

  ipcMain.handle(IPC_CHANNELS.cliListBranches, () => cliService.listBranches())

  ipcMain.handle(IPC_CHANNELS.cliCapabilities, () => cliService.capabilities())

  ipcMain.handle(IPC_CHANNELS.cliPickDirectory, async (event, opts?: PickDirectoryOptions) => {
    const options: OpenDialogOptions = {
      properties: ['openDirectory'],
      title: opts?.title,
      defaultPath: opts?.defaultPath
    }
    const owner = BrowserWindow.fromWebContents(event.sender)
    const result = owner ? await dialog.showOpenDialog(owner, options) : await dialog.showOpenDialog(options)
    return result.canceled || result.filePaths.length === 0 ? null : result.filePaths[0]
  })

  ipcMain.handle(IPC_CHANNELS.cliPickSaveFile, async (event, opts?: PickFileOptions) => {
    const options: SaveDialogOptions = { title: opts?.title, defaultPath: opts?.defaultPath, filters: opts?.filters }
    const owner = BrowserWindow.fromWebContents(event.sender)
    const result = owner ? await dialog.showSaveDialog(owner, options) : await dialog.showSaveDialog(options)
    return result.canceled || !result.filePath ? null : result.filePath
  })

  ipcMain.handle(IPC_CHANNELS.cliPickOpenFile, async (event, opts?: PickFileOptions) => {
    const options: OpenDialogOptions = {
      properties: ['openFile'],
      title: opts?.title,
      defaultPath: opts?.defaultPath,
      filters: opts?.filters
    }
    const owner = BrowserWindow.fromWebContents(event.sender)
    const result = owner ? await dialog.showOpenDialog(owner, options) : await dialog.showOpenDialog(options)
    return result.canceled || result.filePaths.length === 0 ? null : result.filePaths[0]
  })

  ipcMain.handle(IPC_CHANNELS.cliFileSize, (_event, path: string) => stat(path).then(({ size }) => size, () => null))

  ipcMain.handle(IPC_CHANNELS.cliConfigShow, () => cliService.configShow())

  ipcMain.handle(IPC_CHANNELS.cliConfigSetRoots, (_event, roots: string[]) => cliService.configSetRoots(roots))

  ipcMain.handle(IPC_CHANNELS.cliConfigSetOverride, (_event, projectId: string, path: string) =>
    cliService.configSetOverride(projectId, path)
  )
}

/** Sends `cli:progress` to every window. */
export function broadcastCliProgress(payload: CliProgressPayload): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    try {
      win.webContents.send('cli:progress', payload)
    } catch {
      // A bad window must never crash the invoker.
    }
  }
}
