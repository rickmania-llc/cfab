import { ipcMain } from 'electron'
import { IPC_CHANNELS, type GitApi, type Settings, type SettingsPatch } from '../../shared/ipc'
import { registerStoreIpcHandlers, type StoreReaderService } from './storeHandlers'
import { registerWatchIpcHandlers, type WatchService } from './watchHandlers'
import { registerCliIpcHandlers, type CliService } from './cliHandlers'
import { registerSessionIpcHandlers, type AgentLaunchService, type SessionService } from './sessionHandlers'
import { registerLayoutIpcHandlers, type LayoutService } from './layoutHandlers'
import { registerCodeIpcHandlers, type DiffLoaderService, type SourceReaderService } from './codeHandlers'
import { registerGitIpcHandlers } from './gitHandlers'
import { registerNotificationIpcHandlers, type NotificationService } from './notificationHandlers'
import { registerAppIpcHandlers } from './appHandlers'
import { registerSystemIpcHandlers, type SystemService } from './systemHandlers'
import { formatSessionLabel } from '../../shared/agentLaunch'

// Structural interfaces rather than concrete class imports -- this module
// is seeded in R2, before WindowManager (R4) and SettingsStore (R5) exist.
// Both later services just need to satisfy these method shapes; index.ts
// wires the real instances in once they land.
export interface SettingsService {
  get(): Settings | Promise<Settings>
  set(patch: SettingsPatch): Settings | Promise<Settings>
}

export interface WindowService {
  /** `sessionRef` (RD d14-ambient-layer R3, Coordination Pin A) -- additive, optional. */
  openCommandCenter(sessionRef?: string): void | Promise<void>
  openTerminalWindow(sessionId: string, title?: string): void | Promise<void>
}

export interface RegisterIpcHandlersDeps {
  settingsService: SettingsService
  windowService: WindowService
  storeReader: StoreReaderService
  watcherService: WatchService
  cliService: CliService
  sessionService: SessionService
  agentLaunchService: AgentLaunchService
  layoutService: LayoutService
  sourceReader: SourceReaderService
  diffLoader: DiffLoaderService
  gitService: GitApi
  notificationService: NotificationService
  systemService: SystemService
}

/**
 * Registers every `ipcMain.handle` this feature backs with a real
 * service: `settings.*` (SettingsStore, R5), `windows.*` (WindowManager,
 * R4), `store.*` (StoreReader, D:3's `d3-store-read-layer`), `watch.*`
 * (WatcherService, D:4's `d4-watcher-topics`), `cli.*` (CliInvoker, D:5's
 * `d5-cli-invoker`), `sessions.*`/`session:ack` (SessionRegistry, D:6's
 * `d6-session-core`), `layout.*` (LayoutStore, D:7's `d7-workbench-shell`
 * R5), and `notifications.*` (NotificationService, D:14's
 * `d14-ambient-layer` R3), typed against the single-sourced schema in
 * `src/shared/ipc.ts`.
 */
export function registerIpcHandlers(deps: RegisterIpcHandlersDeps): void {
  const {
    settingsService,
    windowService,
    storeReader,
    watcherService,
    cliService,
    sessionService,
    agentLaunchService,
    layoutService,
    sourceReader,
    diffLoader,
    gitService,
    notificationService,
    systemService
  } = deps

  ipcMain.handle(IPC_CHANNELS.settingsGet, () => settingsService.get())
  ipcMain.handle(IPC_CHANNELS.settingsSet, (_event, patch: SettingsPatch) =>
    settingsService.set(patch)
  )
  ipcMain.handle(IPC_CHANNELS.windowsOpenCommandCenter, (_event, sessionRef?: string) =>
    windowService.openCommandCenter(sessionRef)
  )
  // Validated here, not in the renderer: a disabled button is UX, this is the gate.
  ipcMain.handle(IPC_CHANNELS.windowsOpenTerminalWindow, async (_event, sessionId: string) => {
    const info = (await sessionService.list()).find((session) => session.id === sessionId)
    if (!info) throw new Error('windows.openTerminalWindow rejected: unknown session')
    if (info.state === 'exited') throw new Error('windows.openTerminalWindow rejected: session has exited')
    return windowService.openTerminalWindow(sessionId, formatSessionLabel(info))
  })

  registerStoreIpcHandlers({ storeReader })
  registerWatchIpcHandlers({ watcherService })
  registerCliIpcHandlers({ cliService })
  registerSessionIpcHandlers({ sessionService, agentLaunchService })
  registerLayoutIpcHandlers({ layoutService })
  registerCodeIpcHandlers({ sourceReader, diffLoader })
  registerGitIpcHandlers({ gitService })
  registerNotificationIpcHandlers({ notificationService })
  registerAppIpcHandlers({ sessionService })
  registerSystemIpcHandlers({ systemService })
}
