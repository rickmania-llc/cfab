import type { EntityRef } from '../../shared/entity'
import { registerBotsIpcHandlers } from './botsHandlers'
import { ipcMain } from 'electron'
import { IPC_CHANNELS, type BotsApi, type BotsView, type GitApi, type ProjectFile, type SessionSetupApi, type Settings, type SettingsPatch } from '../../shared/ipc'
import { registerStoreIpcHandlers, type StoreReaderService } from './storeHandlers'
import { registerWatchIpcHandlers, type WatchService } from './watchHandlers'
import { registerCliIpcHandlers, type CliService } from './cliHandlers'
import { registerSessionIpcHandlers, type AgentLaunchService, type SessionService } from './sessionHandlers'
import { registerSessionSetupIpcHandlers } from './sessionSetupHandlers'
import { registerLayoutIpcHandlers, type LayoutService } from './layoutHandlers'
import { registerCodeIpcHandlers, type DiffLoaderService, type SourceReaderService } from './codeHandlers'
import { registerGitIpcHandlers } from './gitHandlers'
import { registerNotificationIpcHandlers, type NotificationService } from './notificationHandlers'
import { registerAppIpcHandlers, type QuitService } from './appHandlers'
import type { BacklogApi } from '../../shared/backlogShapes'
import { registerBacklogIpcHandlers } from './backlogHandlers'
import { registerUsageIpcHandlers, type UsageService } from './usageHandlers'
import { registerSystemIpcHandlers, type SystemService } from './systemHandlers'

// Method shapes only, so this module does not depend on the concrete services.
export interface SettingsService {
  get(): Settings | Promise<Settings>
  set(patch: SettingsPatch): Settings | Promise<Settings>
}

export interface WindowService {
  openCommandCenter(): void | Promise<void>
  openTerminalWindow(sessionId: string, title?: string): void | Promise<void>
  showWork(work: EntityRef): void | Promise<void>
  showFile(file: ProjectFile): void | Promise<void>
  showBots(view?: BotsView, id?: string): void | Promise<void>
}

export interface RegisterIpcHandlersDeps {
  settingsService: SettingsService
  windowService: WindowService
  storeReader: StoreReaderService
  watcherService: WatchService
  cliService: CliService
  sessionService: SessionService
  botsService: BotsApi
  quitting: QuitService
  sessionSetup: SessionSetupApi
  agentLaunchService: AgentLaunchService
  layoutService: LayoutService
  sourceReader: SourceReaderService
  diffLoader: DiffLoaderService
  gitService: GitApi
  notificationService: NotificationService
  systemService: SystemService
  usage: UsageService
  backlogReader: BacklogApi
}

/** Registers every `ipcMain.handle` channel; the schema is `src/shared/ipc.ts`. */
export function registerIpcHandlers(deps: RegisterIpcHandlersDeps): void {
  const {
    settingsService,
    windowService,
    storeReader,
    watcherService,
    cliService,
    sessionService,
    botsService,
    quitting,
    sessionSetup,
    agentLaunchService,
    layoutService,
    sourceReader,
    diffLoader,
    gitService,
    notificationService,
    systemService,
    usage,
    backlogReader
  } = deps

  ipcMain.handle(IPC_CHANNELS.settingsGet, () => settingsService.get())
  ipcMain.handle(IPC_CHANNELS.settingsSet, (_event, patch: SettingsPatch) =>
    settingsService.set(patch)
  )
  ipcMain.handle(IPC_CHANNELS.windowsOpenCommandCenter, () => windowService.openCommandCenter())
  // Validated here, not in the renderer: a disabled button is UX, this is the gate.
  ipcMain.handle(IPC_CHANNELS.windowsOpenTerminalWindow, async (_event, sessionId: string) => {
    const info = (await sessionService.list()).find((session) => session.id === sessionId)
    if (!info) throw new Error('windows.openTerminalWindow rejected: unknown session')
    if (info.hold === 'none') throw new Error('windows.openTerminalWindow rejected: this session is not connected')
    if (info.state === 'exited') throw new Error('windows.openTerminalWindow rejected: session has exited')
    return windowService.openTerminalWindow(sessionId, info.name)
  })

  ipcMain.handle(IPC_CHANNELS.windowsShowWork, (_event, work: EntityRef) => windowService.showWork(work))
  ipcMain.handle(IPC_CHANNELS.windowsShowFile, (_event, file: ProjectFile) => windowService.showFile(file))
  ipcMain.handle(IPC_CHANNELS.windowsShowBots, (_event, view?: BotsView, id?: string) => windowService.showBots(view, id))

  registerStoreIpcHandlers({ storeReader })
  registerWatchIpcHandlers({ watcherService })
  registerCliIpcHandlers({ cliService })
  registerSessionIpcHandlers({ sessionService, agentLaunchService })
  registerBotsIpcHandlers(botsService)
  registerLayoutIpcHandlers({ layoutService })
  registerCodeIpcHandlers({ sourceReader, diffLoader })
  registerGitIpcHandlers({ gitService })
  registerNotificationIpcHandlers({ notificationService })
  registerAppIpcHandlers({ quitting })
  registerSessionSetupIpcHandlers({ sessionSetup })
  registerSystemIpcHandlers({ systemService })
  registerUsageIpcHandlers({ usage })
  registerBacklogIpcHandlers(backlogReader)
}
