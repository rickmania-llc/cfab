import { ipcMain } from 'electron'
import { IPC_CHANNELS, type GitApi } from '../../shared/ipc'
import type { GitLineChangeTarget } from '../../shared/types/git'

export interface RegisterGitIpcHandlersDeps {
  gitService: GitApi
}

// Anything that isn't a string reaches the service as '', which every validator refuses.
function str(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function optionalStr(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined
}

function lineTarget(value: unknown): GitLineChangeTarget | undefined {
  if (typeof value !== 'object' || value === null) return undefined
  const raw = value as Record<string, unknown>
  if (typeof raw.ref !== 'string') return undefined
  return typeof raw.base === 'string' ? { ref: raw.ref, base: raw.base } : { ref: raw.ref }
}

// Registers the read-only `git.*` channels; the service validates roots, refs and paths itself.
export function registerGitIpcHandlers({ gitService }: RegisterGitIpcHandlersDeps): void {
  ipcMain.handle(IPC_CHANNELS.gitRepoInfo, (_event, root: unknown) => gitService.repoInfo(str(root)))
  ipcMain.handle(IPC_CHANNELS.gitStatus, (_event, root: unknown) => gitService.status(str(root)))
  ipcMain.handle(IPC_CHANNELS.gitListBranches, (_event, root: unknown, base: unknown) =>
    gitService.listBranches(str(root), optionalStr(base))
  )
  ipcMain.handle(IPC_CHANNELS.gitCompare, (_event, root: unknown, base: unknown, head: unknown) =>
    gitService.compare(str(root), str(base), str(head))
  )
  ipcMain.handle(
    IPC_CHANNELS.gitCompareFile,
    (_event, root: unknown, base: unknown, head: unknown, relPath: unknown, oldRelPath: unknown) =>
      gitService.compareFile(str(root), str(base), str(head), str(relPath), optionalStr(oldRelPath))
  )
  ipcMain.handle(IPC_CHANNELS.gitReadBlob, (_event, root: unknown, ref: unknown, relPath: unknown) =>
    gitService.readBlob(str(root), str(ref), str(relPath))
  )
  ipcMain.handle(IPC_CHANNELS.gitListTreeDir, (_event, root: unknown, ref: unknown, relPath: unknown) =>
    gitService.listTreeDir(str(root), str(ref), str(relPath))
  )
  ipcMain.handle(IPC_CHANNELS.gitListFiles, (_event, root: unknown, ref: unknown) =>
    gitService.listFiles(str(root), optionalStr(ref))
  )
  ipcMain.handle(IPC_CHANNELS.gitPatch, (_event, root: unknown, base: unknown, head: unknown) =>
    gitService.patch(str(root), str(base), str(head))
  )
  ipcMain.handle(IPC_CHANNELS.gitLineChanges, (_event, root: unknown, relPath: unknown, target: unknown) =>
    gitService.lineChanges(str(root), str(relPath), lineTarget(target))
  )
  ipcMain.handle(IPC_CHANNELS.gitDrift, (_event, root: unknown, commit: unknown, branch: unknown) =>
    gitService.drift(str(root), str(commit), str(branch))
  )
}
