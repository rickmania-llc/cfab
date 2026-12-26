import { ipcMain } from 'electron'
import { IPC_CHANNELS } from '../../shared/ipc'
import type { DiffFileReconstruction, DiffLoadResult, SourceEntry, SourceFileReadResult } from '../../shared/types/code'

// Structural interfaces (mirrors D:3's `storeHandlers.ts`/D:4's
// `watchHandlers.ts` pattern) rather than concrete class imports -- this
// module only ever reaches for the `source.*`/`diff.*` surfaces' own methods.
export interface SourceReaderService {
  listDir(root: string, relPath: string): Promise<SourceEntry[] | null>
  readFile(root: string, relPath: string): Promise<SourceFileReadResult>
}

export interface DiffLoaderService {
  loadArtifact(diffArtifactPath: string, runRef?: string): Promise<DiffLoadResult>
  reconstructFile(diffArtifactPath: string, filePath: string, runRef?: string): Promise<DiffFileReconstruction>
}

export interface RegisterCodeIpcHandlersDeps {
  sourceReader: SourceReaderService
  diffLoader: DiffLoaderService
}

/**
 * Registers `ipcMain.handle` for the `source.*` (RD R1/R2) and `diff.*` (RD
 * R4) channels, typed against the single-sourced `src/shared/ipc.ts` schema.
 * Called from `registerIpcHandlers` (`registerHandlers.ts`), alongside every
 * other domain's own register* function.
 */
export function registerCodeIpcHandlers(deps: RegisterCodeIpcHandlersDeps): void {
  const { sourceReader, diffLoader } = deps

  ipcMain.handle(IPC_CHANNELS.sourceListDir, (_event, root: string, relPath: string) =>
    sourceReader.listDir(root, relPath)
  )

  ipcMain.handle(IPC_CHANNELS.sourceReadFile, (_event, root: string, relPath: string) =>
    sourceReader.readFile(root, relPath)
  )

  ipcMain.handle(IPC_CHANNELS.diffLoadArtifact, (_event, diffArtifactPath: string, runRef?: string) =>
    diffLoader.loadArtifact(diffArtifactPath, runRef)
  )

  ipcMain.handle(
    IPC_CHANNELS.diffReconstructFile,
    (_event, diffArtifactPath: string, filePath: string, runRef?: string) =>
      diffLoader.reconstructFile(diffArtifactPath, filePath, runRef)
  )
}
