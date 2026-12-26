import { ipcMain, BrowserWindow, dialog, type OpenDialogOptions, type SaveDialogOptions } from 'electron'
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

// Structural interface (mirrors D:2's `registerHandlers.ts` / D:3's
// `storeHandlers.ts` / D:4's `watchHandlers.ts` pattern) rather than a
// concrete `CliInvoker` import -- this module only ever reaches for the
// four methods the `cli.*` channels back.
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

/**
 * Registers `ipcMain.handle` for the four `cli.*` channels (RD R5), typed
 * against the single-sourced `src/shared/ipc.ts` schema. Called from
 * `registerIpcHandlers` (`registerHandlers.ts`), alongside `settings.*`/
 * `windows.*`/`store.*`/`watch.*`. This is where the unidirectional-loop
 * discipline (locked D4) is enforced structurally: a handler resolves the
 * service's typed result and stops -- it never reaches into renderer or
 * store-derived state itself; the visible update after a successful
 * mutation is always D:4's watcher event, never something this handler
 * triggers.
 */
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

  ipcMain.handle(IPC_CHANNELS.cliConfigShow, () => cliService.configShow())

  ipcMain.handle(IPC_CHANNELS.cliConfigSetRoots, (_event, roots: string[]) => cliService.configSetRoots(roots))

  ipcMain.handle(IPC_CHANNELS.cliConfigSetOverride, (_event, projectId: string, path: string) =>
    cliService.configSetOverride(projectId, path)
  )
}

/**
 * Broadcasts a `cli:progress` event to every live renderer (RD R9). Mirrors
 * `SubscriptionRegistry.broadcastToAll`'s pattern (D:4's `subscriptions.
 * ts`) independently rather than reaching into D:4's private registry --
 * each feature owns its own tiny broadcast, both converging on the same
 * `webContents.send` primitive. `main/index.ts` wires this as `CliInvoker`'s
 * `onProgress` callback.
 */
export function broadcastCliProgress(payload: CliProgressPayload): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed() || win.webContents.isDestroyed()) continue
    try {
      win.webContents.send('cli:progress', payload)
    } catch {
      // A bad window must never crash the invoker (mirrors D:4's broadcast defense).
    }
  }
}
