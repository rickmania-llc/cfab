import { ipcMain } from 'electron'
import { IPC_CHANNELS } from '../../shared/ipc'
import type { BacklogApi, TrailOf } from '../../shared/backlogShapes'

export function registerBacklogIpcHandlers(backlog: BacklogApi): void {
  ipcMain.handle(IPC_CHANNELS.backlogCounts, () => backlog.counts())
  ipcMain.handle(IPC_CHANNELS.backlogList, (_event, project: string) => backlog.list(project))
  ipcMain.handle(IPC_CHANNELS.backlogItem, (_event, name: string) => backlog.item(name))
  ipcMain.handle(IPC_CHANNELS.backlogChanges, (_event, project: string, items: string[]) => backlog.changes(project, items))
  ipcMain.handle(IPC_CHANNELS.backlogTrail, (_event, of: TrailOf) => backlog.trail(of))
  ipcMain.handle(IPC_CHANNELS.backlogProposals, (_event, project: string) => backlog.proposals(project))
  ipcMain.handle(IPC_CHANNELS.backlogProposal, (_event, project: string, id: string) => backlog.proposal(project, id))
  ipcMain.handle(IPC_CHANNELS.backlogPastRuns, (_event, project: string) => backlog.pastRuns(project))
}
