import { app, BrowserWindow, Menu, Notification } from 'electron'
import { spawn } from 'node:child_process'
import { constants as fsConstants, statSync } from 'node:fs'
import { access, readFile, realpath, stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import { isAbsolute, join } from 'node:path'
import { registerAppProtocolAsPrivileged, registerAppProtocolHandler } from './protocol'
import { WindowManager } from './WindowManager'
import { SettingsStore } from './SettingsStore'
import { registerIpcHandlers } from './ipc/registerHandlers'
import {
  broadcastSessionLaunchState,
  broadcastSessionRemoved,
  broadcastSessionsChanged,
  broadcastSessionStateToUnattachedViews
} from './ipc/sessionHandlers'
import { StoreReader } from './store/StoreReader'
import { BacklogReader } from './store/backlogReader'
import { hasCfabDirOverride, namedCfabDir, resolveCfabDir } from './store/readScope'
import { WatcherService } from './watch/WatcherService'
import { CliInvoker } from './cli/CliInvoker'
import { getCliExecutable, resolveCliExecutable, setCliExecutable } from './cli/cliPath'
import { SetupService } from './system/SetupService'
import { parseCliVersion, readBuildInfo } from './system/buildInfo'
import { findPathCli } from './system/pathCli'
import { UsageWatch } from './system/UsageWatch'
import { spawnCfab } from './cli/spawn'
import { broadcastSystemChanged } from './ipc/systemHandlers'
import { broadcastUsageChanged } from './ipc/usageHandlers'
import { broadcastCliProgress } from './ipc/cliHandlers'
import { fireWarmupPing } from './cli/warmup'
import { SessionSetupService } from './sessions/SessionSetupService'
import { SessionRegistry } from './sessions/SessionRegistry'
import { makeSystemNotices } from './notifications/systemNotices'
import { spawnSessionPty } from './sessions/spawn'
import { BotDirectory, claudeSessionsFolder } from './sessions/BotDirectory'
import { systemClock } from './sessions/held/clock'
import { connectToSocket } from './sessions/held/HelperConnection'
import { BotRuns } from './sessions/botRuns'
import { Conversations } from './sessions/conversations'
import { IndexProgress } from './sessions/indexProgress'
import { HeldLauncher } from './sessions/held/HeldLauncher'
import { HeldSessions } from './sessions/held/HeldSessions'
import { systemWatch } from './sessions/held/folderWatch'
import { agyIndexSkill, resolvePlaces } from './sessions/held/places'
import { SwitchWatch } from './sessions/held/switchWatch'
import { Processes } from './sessions/held/processes'
import { RecordStore } from './sessions/held/RecordStore'
import { CrewSince } from './sessions/crewSince'
import { SeenStops } from './sessions/seenStops'
import { ViewGate } from './sessions/viewGate'
import { AgentLaunchCoordinator } from './sessions/AgentLaunchCoordinator'
import { AgentCapabilityService, resolveExecutable, runBoundedCommand } from './agents/AgentCapabilityService'
import { CapabilityCache } from './agents/capabilityCache'
import { LayoutStore } from './LayoutStore'
import { SourceRootReader } from './code/sourceRootReader'
import { GitService } from './git/GitService'
import { isAllowedProjectRoot, ProjectRootCache } from './watch/projectRootAllowlist'
import { loadDiffArtifact, reconstructDiffFile } from './code/diffArtifactLoader'
import type { DiffLoaderService } from './ipc/codeHandlers'
import { Quitting } from './quitPlan'
import { NotificationService } from './notifications/NotificationService'
import { broadcastNotificationCleared, broadcastNotificationFired } from './ipc/notificationHandlers'
import { runScopedTopicRunId } from './watch/factoryTopics'
import { isPaused, isTerminal } from '../shared/runStatus'
import { getRun as getFactoryRunState, getRuns as getFactoryRuns } from './store/loaders/factory'
import type { WorkbenchSessionState } from '../shared/ipc'
import { THEMES } from '../shared/themes'
import standardLayoutJson from '../renderer/workbench/standardLayout.json'

// The shipped layout, used when the stored one is missing or unreadable. The renderer imports the same JSON file,
// so the two cannot drift. The cast is needed because a JSON import types `orientation` as a plain string.
const FALLBACK_LAYOUT = standardLayoutJson as unknown as WorkbenchSessionState

// Explicit, on top of each window's `sandbox: true`; must run before `app.whenReady()`.
// Never call `app.disableHardwareAcceleration()`: it would break the terminal's WebGL renderer.
app.enableSandbox()

// Must also run before `whenReady()`.
registerAppProtocolAsPrivileged()

// Before any service is built, so every `cfab` the app starts is the one resolved here.
setCliExecutable(resolveCliExecutable({
  packaged: app.isPackaged,
  resourcesPath: process.resourcesPath,
  env: process.env,
  exists: (path) => {
    try {
      return statSync(path).isFile()
    } catch {
      return false
    }
  }
}))

const preloadPath = join(__dirname, '../preload/index.js')
const rendererDir = join(__dirname, '../renderer')

const settingsStore = new SettingsStore()
const windowManager: WindowManager = new WindowManager({
  preloadPath,
  getAppearance: async () => {
    const settings = await settingsStore.get()
    return { revision: settings.settingsRevision, appearance: settings.appearance }
  },
  onSeen: (webContents, isSeen) => viewGate.windowSeen(webContents, isSeen),
  // On a Mac the app goes on without a window, and so does what it holds.
  onClose: (isLast) => process.platform !== 'darwin' && quitting.windowCloses(isLast)
})
// Built before StoreReader, which takes it in its constructor. A mutation does not update the UI from here:
// the watcher's events do that.
const cliInvoker = new CliInvoker({
  getCfabDir: async () => resolveCfabDir(await settingsStore.get()),
  onProgress: (payload) => broadcastCliProgress(payload),
  onBranchSwitched: () => watcherService.recheckBranch()
})
// `getCfabDir` reads the settings each time, so a cfab-dir override applies without a restart.
const storeReader = new StoreReader({
  getCfabDir: async () => resolveCfabDir(await settingsStore.get()),
  contextStalenessSource: cliInvoker,
  testConfigViewSource: cliInvoker,
  roadmapViewSource: cliInvoker
})
const backlogReader = new BacklogReader({
  getCfabDir: async () => resolveCfabDir(await settingsStore.get()),
  source: cliInvoker
})
const systemNotices = makeSystemNotices({
  run: spawn,
  electron: (words) => (Notification.isSupported() ? new Notification(words) : null),
  clock: systemClock
})
// Built before SessionRegistry and WatcherService, whose hooks call it.
const notificationService = new NotificationService({
  getSettings: () => settingsStore.get(),
  windowManager,
  bots: () => botDirectory.list(),
  attendance: (id) => botDirectory.attendance(id),
  clock: systemClock,
  make: systemNotices.make
})
notificationService.onRecordFired((record) => broadcastNotificationFired(record))
notificationService.onRecordCleared((id) => broadcastNotificationCleared(id))

// `onSessionState` also reaches the windows with no view attached to the session (status dots and counts).
// Attached ones are skipped: the session's own sink already serves them.
const sessionRegistry = new SessionRegistry({
  getSettings: () => settingsStore.get(),
  onSessionState: (session, state, meta) => {
    botDirectory.changed()
    broadcastSessionStateToUnattachedViews(
      { id: session.id, state, meta },
      (webContents) => sessionRegistry.getViewRole(session.id, webContents) !== undefined
    )
  },
  // The pop-out closes first so the removed session's own window is gone before
  // any renderer can react to the broadcast every roster re-fetches on.
  onSessionRemoved: (id) => {
    windowManager.closeTerminalWindow(id)
    broadcastSessionRemoved({ id })
    botDirectory.changed()
  },
  onLaunchState: (id, launchStartup) => broadcastSessionLaunchState({ id, launchStartup })
})
const account = { env: process.env, uid: process.getuid?.() ?? 0, home: homedir() }
const processes = new Processes('/proc')
const recordStore = new RecordStore({
  records: resolvePlaces(account).records,
  uid: account.uid,
  processes,
  clock: systemClock,
  watch: systemWatch,
  onChanged: () => botDirectory.changed(),
  onGone: () => botDirectory.processGone()
})
const heldSessions = new HeldSessions({
  record: (id) => recordStore.get(id),
  processes,
  clock: systemClock,
  connect: connectToSocket,
  uid: account.uid,
  version: app.getVersion(),
  showBots: () => void windowManager.showBots(),
  onJoined: () => botDirectory.changed(),
  onInput: (id, since) => botDirectory.sawStop(id, since),
  onFollowed: () => botDirectory.changed(),
  onOpened: (id) => heldLauncher.viewOpened(id)
})
const viewGate = new ViewGate(sessionRegistry, heldSessions, systemClock, () => windowManager.workbenchContents())
const heldLauncher = new HeldLauncher({
  platform: process.platform,
  account,
  processes,
  clock: systemClock,
  records: () => recordStore.all().map((entry) => entry.record),
  facts: () => heldSessions.knownFacts(),
  store: async () => namedCfabDir(await settingsStore.get()),
  cli: () => getCliExecutable().executable,
  refresh: () => recordStore.readAll(),
  open: (command, cwd, size, store) => spawnSessionPty({ agentType: 'agent', cwd, launchCommand: command, size, store }),
  onChanged: () => botDirectory.changed()
})
const seenStops = new SeenStops({ file: join(app.getPath('userData'), 'bots.json') })
// In front of the registry: every list, view and start goes through it.
const botDirectory = new BotDirectory({
  records: recordStore,
  app: sessionRegistry,
  views: viewGate,
  launcher: heldLauncher,
  ownWindows: (id) => viewGate.joined(id),
  seen: seenStops,
  watchInput: (stops) => heldSessions.watchInput(stops),
  following: heldSessions.following,
  clock: systemClock,
  watch: systemWatch,
  namesFolder: claudeSessionsFolder(account),
  store: async () => resolveCfabDir(await settingsStore.get()),
  epicTitle: async (epic) => (await storeReader.getEpic(epic))?.name,
  settle: () => cliInvoker.settleSessions(),
  endSessions: (ids) => cliInvoker.endSessions(ids),
  renameSession: (id, name) => cliInvoker.renameSession(id, name),
  linkSession: (id, work) => cliInvoker.linkSession(id, work),
  conversations: new Conversations({ account, clock: systemClock }),
  hasWork: async ({ epic, feature, roadmap, project }) => {
    if (project) return (await storeReader.getProjects()).projects.some((each) => each.id === project)
    if (!epic) return true
    if (feature) return (await storeReader.getFeature(epic, feature)) !== null
    const found = await storeReader.getEpic(epic)
    return found !== null && (!roadmap || (await storeReader.getRoadmap(epic, roadmap)).state !== 'not_found')
  },
  onEnded: (id) => {
    windowManager.closeTerminalWindow(id)
    broadcastSessionRemoved({ id })
  },
  runs: new BotRuns({
    store: async () => resolveCfabDir(await settingsStore.get()),
    runs: (store) => getFactoryRuns(store),
    run: (store, id) => getFactoryRunState(store, id)
  }),
  documentsOf: async (epic, slug) => {
    const feature = await storeReader.getFeature(epic, slug)
    return feature ? { hasFrd: feature.frd_content.trim() !== '', hasRd: feature.rds.length > 0, hasPlan: feature.plans.length > 0 } : undefined
  },
  indexFailure: async (id) => {
    const project = (await storeReader.getProjects()).projects.find((each) => each.id === id)
    return project?.status === 'failed' ? 'The run was given up.' : null
  },
  indexedAt: async (id) => {
    const project = (await storeReader.getProjects()).projects.find((each) => each.id === id)
    return project?.status === 'complete' && project.indexed_at ? Date.parse(project.indexed_at) || null : null
  },
  indexing: new IndexProgress({
    clock: systemClock,
    read: async (project) => {
      const result = await cliInvoker.getIndexProgress(project)
      return result.ok ? result.data : null
    },
    onChanged: () => botDirectory.changed()
  }),
  processes,
  onChanged: () => {
    broadcastSessionsChanged()
    void notificationService.botsChanged()
    void botDirectory.list().then((bots) => usageWatch.botsChanged(bots), () => undefined)
  }
})
const usageWatch = new UsageWatch({
  clock: systemClock,
  env: process.env,
  settings: async () => (await settingsStore.get()).usage,
  find: (client) => resolveExecutable(client, process.env),
  run: async (executable, argv, cwd, env, limitMs) => (await runBoundedCommand(executable, argv, cwd, env, undefined, limitMs)).stdout,
  isSeen: () => BrowserWindow.getAllWindows().some((win) => !win.isDestroyed() && win.isVisible() && !win.isMinimized()),
  onChanged: broadcastUsageChanged
})
const capabilityService = new AgentCapabilityService({
  cache: new CapabilityCache(join(app.getPath('userData'), 'agent-capabilities.json'))
})
const quitting: Quitting = new Quitting({
  clock: systemClock,
  sessions: () => botDirectory.list(),
  lastKnown: () => botDirectory.lastKnown(),
  startsDecided: () => botDirectory.startsDecided(),
  ask: (question) => windowManager.askToQuit(question),
  notify: ({ title, body }) => systemNotices.showDetached(title, body),
  endOwn: () => botDirectory.killAll(),
  quit: () => {
    systemNotices.stop()
    app.quit()
  }
})
const crewSince = new CrewSince({
  seen: seenStops,
  clock: systemClock,
  bots: async () => [...await botDirectory.list(), ...await botDirectory.listEnded()],
  runs: async () => (await getFactoryRuns(resolveCfabDir(await settingsStore.get()))).runs,
  feature: (epic, slug) => storeReader.getFeature(epic, slug),
  epic: (slug) => storeReader.getEpic(slug),
  onChanged: broadcastSessionsChanged
})
const agentLaunchCoordinator = new AgentLaunchCoordinator({
  settingsStore,
  capabilityService,
  sessionRegistry: botDirectory,
  hasAgyIndexSkill: () => access(agyIndexSkill(account)).then(() => true, () => false)
})
settingsStore.onChanged((settings) => {
  botDirectory.storeChanged()
  crewSince.storeChanged()
  void usageWatch.settingsChanged()
  const background = THEMES[settings.appearance.theme].colors.background
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isDestroyed()) continue
    // Keeps the native canvas, shown on resize and reload, in step with the theme.
    win.setBackgroundColor(background)
    if (!win.webContents.isDestroyed()) win.webContents.send('settings:changed', settings)
  }
})
// The CLI-resolved project roots: the allowlist for every renderer-supplied source root.
const getProjectRoots = async (): Promise<string[]> => {
  const result = await cliInvoker.listProjects()
  // Throw on a CLI failure so ProjectRootCache keeps its last-known-good list; returning [] would replace it with
  // an empty allowlist for the whole cache TTL.
  if (!result.ok) {
    throw new Error(
      `list projects failed: ${result.code ?? 'UNKNOWN'}${result.message ? ` -- ${result.message}` : ''}`
    )
  }
  // Unresolved projects carry no path and an older cfab echoes bare folder names, which would resolve
  // against this process's cwd; only absolute paths may enter the allow-list.
  return (result.data ?? []).flatMap((project) => (project.path && isAbsolute(project.path) ? [project.path] : []))
}
// The read-only git views for the Code section; roots must pass the same project allowlist the source watch uses.
const gitProjectRoots = new ProjectRootCache(getProjectRoots)
const gitService = new GitService({
  isAllowedRoot: (root) =>
    isAllowedProjectRoot(root, {
      getCfabDir: async () => resolveCfabDir(await settingsStore.get()),
      projectRoots: gitProjectRoots
    })
})
// `onCorrelationInput` feeds each session's last-activity line.
const watcherService = new WatcherService({
  getCfabDir: async () => resolveCfabDir(await settingsStore.get()),
  getProjectRoots,
  gitWatchDirs: (root) => gitService.watchDirs(root),
  onCoalescedEvent: (event) => {
    // eslint-disable-next-line no-console
    console.log(`[watch] topic:${event.topic} count=${event.count} reread=${event.reread}`)

    // Run-lifecycle notifications; the service dedupes, and an unknown status never notifies.
    const runId = runScopedTopicRunId(event.topic)
    if (runId) {
      void (async () => {
        const cfabDir = resolveCfabDir(await settingsStore.get())
        const run = await getFactoryRunState(cfabDir, runId)
        if (!run) return
        const { epic_slug: epic, feature_slug: slug } = run
        const feature = epic && slug ? await storeReader.getFeature(epic, slug).catch(() => null) : null
        const called = feature?.name ?? slug
        if (isTerminal(run.status)) {
          await notificationService.notifyRunTerminal(runId, run.status, called)
        } else if (isPaused(run) && run.testing_pause) {
          await notificationService.notifyRunPaused(runId, run.testing_pause, called)
        }
      })().catch((err: unknown) => {
        // eslint-disable-next-line no-console
        console.error('[notifications] run-lifecycle check failed:', err)
      })
    }
  },
  onEntityInvalidate: (topic) => {
    storeReader.invalidate(topic)
    backlogReader.dropForTopic(topic)
    if (topic.startsWith('factory/runs')) botDirectory.runsChanged()
    if (topic.startsWith('knowledge/')) botDirectory.knowledgeChanged(/^knowledge\/([^/*]+)\/\*$/.exec(topic)?.[1] ?? null)
    if (topic === 'branch' || topic.startsWith('planning/')) botDirectory.storeChanged()
    if (topic === 'branch' || topic.startsWith('planning/') || topic.startsWith('factory/runs')) crewSince.storeChanged()
  },
  onManualRefresh: () => {
    void storeReader.handleStoreReloaded()
    backlogReader.dropAll()
    botDirectory.storeChanged()
    crewSince.storeChanged()
  },
  onWatchError: (err) => {
    // eslint-disable-next-line no-console
    console.error('[watch] error:', err)
  },
  onCorrelationInput: (input) => {
    sessionRegistry.correlateActivity(input)
    botDirectory.correlateActivity(input)
  }
})

// After the watcher, which a setup that creates the store must restart.
const setupService = new SetupService({
  userDataPath: app.getPath('userData'),
  appVersion: app.getVersion(),
  packaged: app.isPackaged,
  cli: cliInvoker,
  getCliExecutable,
  restartWatcher: () => watcherService.restartStoreTree(),
  broadcastReload: () => watcherService.refresh(),
  onChanged: (info) => broadcastSystemChanged(info),
  isStoreOverridden: async () => hasCfabDirOverride(await settingsStore.get()),
  readBuildInfo: () =>
    readBuildInfo({
      packaged: app.isPackaged,
      appVersion: app.getVersion(),
      resourcesPath: process.resourcesPath,
      readText: (path) => readFile(path, 'utf-8').catch(() => null)
    }),
  queryCliVersion: async () => parseCliVersion((await spawnCfab(['--version'])).stdout),
  findPathCli: (cli) =>
    findPathCli({
      cli,
      pathEnv: process.env.PATH,
      fs: {
        isExecutableFile: async (path) => {
          try {
            if (!(await stat(path)).isFile()) return false
            await access(path, fsConstants.X_OK)
            return true
          } catch {
            return false
          }
        },
        realpath: (path) => realpath(path)
      },
      queryVersion: async (path, timeoutMs) =>
        parseCliVersion((await spawnCfab(['--version'], { executable: path, timeoutMs })).stdout)
    })
})
// What the pages say about the switch is read again with the state of the system.
const switchWatch = new SwitchWatch(resolvePlaces(account).off, systemWatch, systemClock, () => broadcastSystemChanged(setupService.getInfo()))
const layoutStore = new LayoutStore({ shippedDefault: FALLBACK_LAYOUT })
const sourceRootReader = new SourceRootReader({
  getCfabDir: async () => resolveCfabDir(await settingsStore.get())
})
const diffArtifactLoaderService: DiffLoaderService = {
  loadArtifact: async (diffArtifactPath, runRef) =>
    loadDiffArtifact(resolveCfabDir(await settingsStore.get()), diffArtifactPath, runRef),
  reconstructFile: async (diffArtifactPath, filePath, runRef) =>
    reconstructDiffFile(resolveCfabDir(await settingsStore.get()), diffArtifactPath, filePath, runRef)
}

app.whenReady().then(async () => {
  // No application menu: the app has its own UI for everything. WindowManager adds reload and devtools keys in dev.
  Menu.setApplicationMenu(null)

  const readyAt = Date.now()

  // Before any window loads, or its first `app://` request has no handler.
  registerAppProtocolHandler(rendererDir, async () => resolveCfabDir(await settingsStore.get()))

  registerIpcHandlers({
    settingsService: settingsStore,
    windowService: windowManager,
    storeReader,
    watcherService,
    cliService: cliInvoker,
    sessionService: botDirectory,
    botsService: crewSince,
    agentLaunchService: agentLaunchCoordinator,
    layoutService: layoutStore,
    sourceReader: sourceRootReader,
    diffLoader: diffArtifactLoaderService,
    gitService,
    notificationService,
    quitting,
    sessionSetup: new SessionSetupService({
      cli: cliInvoker,
      namedStore: async () => namedCfabDir(await settingsStore.get()),
      home: homedir(),
      onChanged: () => void setupService.recheck().catch((error: unknown) => console.error('[setup] checking again failed:', error))
    }),
    systemService: setupService,
    usage: usageWatch,
    backlogReader
  })

  // Not awaited, so it cannot delay the window; it never throws.
  void storeReader.checkManifest().then((result) => {
    if (result.state !== 'supported') {
      // eslint-disable-next-line no-console
      console.warn(`[store] manifest check: ${result.state}`)
    }
  })

  // Not awaited either: a watcher that is slow or fails to start does not hold up the window.
  void watcherService.start().catch((err: unknown) => {
    // eslint-disable-next-line no-console
    console.error('[watch] failed to start:', err)
  })

  botDirectory.start()
  switchWatch.start()
  // The directory has just read the file.
  seenStops.noteStart()
  app.on('browser-window-focus', (_event, window) => {
    botDirectory.windowFocused(window.webContents)
    usageWatch.windowSeen()
  })
  app.on('browser-window-blur', () => botDirectory.windowBlurred())

  // `loadURL` resolves only once the page has loaded, so a `did-finish-load` listener added after it never fires.
  await windowManager.createWorkbench()
  console.log(`[startup] cold start to interactive: ${Date.now() - readyAt}ms`)
  usageWatch.start()
  // Off the first-paint path, so neither the warm-up ping nor the setup check delays the window.
  void settingsStore.get().then((settings) => fireWarmupPing(resolveCfabDir(settings)))
  void setupService.evaluateAtLaunch().catch((err: unknown) => {
    console.error('[setup] launch evaluation failed:', err)
  })

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      void windowManager.createWorkbench()
    }
  })
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})

app.on('before-quit', (event) => {
  if (quitting.quitAsked()) event.preventDefault()
  // What helper agents ask is held for this app only; their terminals get it before the process ends.
  else {
    botDirectory.stop()
    switchWatch.stop()
    usageWatch.stop()
  }
})
