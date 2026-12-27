import { ipcMain } from 'electron'
import { IPC_CHANNELS } from '../../shared/ipc'
import type { DiffFileReconstruction, DiffLoadResult, SourceEntry, SourceFileReadResult } from '../../shared/types/code'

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
