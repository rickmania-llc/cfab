import { app, BrowserWindow, Menu } from 'electron'
import { constants as fsConstants, statSync } from 'node:fs'
import { access, readFile, realpath, stat } from 'node:fs/promises'
import { isAbsolute, join } from 'node:path'
import { registerAppProtocolAsPrivileged, registerAppProtocolHandler } from './protocol'
import { WindowManager } from './WindowManager'
import { SettingsStore } from './SettingsStore'
import { registerIpcHandlers } from './ipc/registerHandlers'
import {
  broadcastSessionLaunchState,
  broadcastSessionRemoved,
  broadcastSessionStateToUnattachedViews
} from './ipc/sessionHandlers'
import { StoreReader } from './store/StoreReader'
import { hasCfabDirOverride, resolveCfabDir } from './store/readScope'
import { WatcherService } from './watch/WatcherService'
import { CliInvoker } from './cli/CliInvoker'
import { getCliExecutable, resolveCliExecutable, setCliExecutable } from './cli/cliPath'
import { SetupService } from './system/SetupService'
import { parseCliVersion, readBuildInfo } from './system/buildInfo'
import { findPathCli } from './system/pathCli'
import { spawnCfab } from './cli/spawn'
import { broadcastSystemChanged } from './ipc/systemHandlers'
import { broadcastCliProgress } from './ipc/cliHandlers'
import { fireWarmupPing } from './cli/warmup'
import { SessionRegistry } from './sessions/SessionRegistry'
import { AgentLaunchCoordinator } from './sessions/AgentLaunchCoordinator'
import { AgentCapabilityService } from './agents/AgentCapabilityService'
import { CapabilityCache } from './agents/capabilityCache'
import { LayoutStore } from './LayoutStore'
import { SourceRootReader } from './code/sourceRootReader'
import { GitService } from './git/GitService'
import { isAllowedProjectRoot, ProjectRootCache } from './watch/projectRootAllowlist'
import { loadDiffArtifact, reconstructDiffFile } from './code/diffArtifactLoader'
import type { DiffLoaderService } from './ipc/codeHandlers'
import { NotificationService } from './notifications/NotificationService'
import { broadcastNotificationFired } from './ipc/notificationHandlers'
import { runScopedTopicRunId } from './watch/factoryTopics'
import { isPaused, isTerminal } from '../shared/runStatus'
import { getRun as getFactoryRunState } from './store/loaders/factory'
import type { WorkbenchSessionState } from '../shared/ipc'
import { THEMES } from '../shared/themes'
import standardLayoutJson from '../renderer/workbench/standardLayout.json'

// LayoutStore's shipped emergency default (RD d7-workbench-shell R5) --
// used only when a stored blob is missing/corrupt/version-mismatched. The
// very same JSON file the renderer applies as its one standard workbench
// state (`src/renderer/workbench/standardLayout.ts`), imported directly
// rather than duplicated. A pure JSON import has no module-eval side
// effects, so it is safe for a plain-Node main process to import from
// anywhere in the source tree.
//
// D:17 R6 widened that file from a bare dock blob to the whole v3
// `WorkbenchSessionState` (dock + every universe's records + the active
// universe + the plain-chrome rail/drawer geometry). Both processes keep
// reading the SAME file, so the shipped default cannot drift between them.
//
// `standardLayoutJson`'s `dock.grid.orientation` is a plain string in the
// `.json` file; cast once here rather than fighting field-by-field
// literal-widening (mirrors `standardLayout.ts`'s own cast, kept
// independent here since main does not import renderer-only modules).
const FALLBACK_LAYOUT = standardLayoutJson as unknown as WorkbenchSessionState

// D13 belt-and-braces (RD R2): explicit, in addition to every
// BrowserWindow's own `sandbox:true` webPreferences (WindowManager). MUST
// run before `app.whenReady()`. Never enable `@electron/remote` /
// `enableRemoteModule`; never call `app.disableHardwareAcceleration()`
// (would break xterm's later WebGL, D:13).
app.enableSandbox()

// Privileged-scheme registration must also happen before `whenReady()`
// (RD R3).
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
const windowManager = new WindowManager({
  preloadPath,
  getAppearance: async () => {
    const settings = await settingsStore.get()
    return { revision: settings.settingsRevision, appearance: settings.appearance }
  }
})
// CliInvoker (D:5) -- constructed before StoreReader below so R-C1's
// `getStaleness` can wire it in as `contextStalenessSource` at construction
// time (StoreReader has no setter for this, only a constructor dep). Same
// live-settings convention as every other service here: same live
// cfab-dir override convention as StoreReader/WatcherService. The sole
// main-process gateway that spawns `cfab <verb> ...`; completes a
// mutation and stops (locked D4) -- the visible update is always the
// watcher's own `topic:<name>`/`store:reloaded` event, never something
// this invoker triggers itself. `onProgress` (R9) broadcasts to every live
// renderer via cliHandlers.ts's own tiny broadcast helper -- CliInvoker
// never reaches into D:4's SubscriptionRegistry directly.
const cliInvoker = new CliInvoker({
  getCfabDir: async () => resolveCfabDir(await settingsStore.get()),
  onProgress: (payload) => broadcastCliProgress(payload),
  onBranchSwitched: () => watcherService.recheckBranch()
})
// StoreReader (D:3) -- `getCfabDir` always re-reads through
// SettingsStore.get() (its own cache is source-of-truth) so a runtime
// cfab-dir override takes effect on the very next read, no restart.
// `contextStalenessSource: cliInvoker` (R-C1, d16-desktop-punch-list) --
// `getStaleness` routes through it for the real `context status`/`context
// overview --with-staleness` calls.
const storeReader = new StoreReader({
  getCfabDir: async () => resolveCfabDir(await settingsStore.get()),
  contextStalenessSource: cliInvoker,
  testConfigViewSource: cliInvoker,
  roadmapViewSource: cliInvoker
})
// NotificationService (D:14) -- constructed before SessionRegistry below so
// its `notifySessionState` method can be wired as SessionRegistry's own
// `onSessionState` hook (same "construct the consumer first, wire the
// producer's hook to it" ordering `sessionRegistry`/`watcherService`
// already establish for `onCorrelationInput`). Only depends on
// `settingsStore`/`windowManager`, both already constructed above.
const notificationService = new NotificationService({
  getSettings: () => settingsStore.get(),
  windowManager
})
notificationService.onRecordFired((record) => broadcastNotificationFired(record))

// SessionRegistry (D:6) -- constructed before WatcherService below so its
// `correlateActivity` method can be wired as `onCorrelationInput`. Same
// live-settings convention as every other service here: `getSettings`
// always re-reads through `SettingsStore.get()`, so a runtime
// `scrollback-ring-size`/`waiting-detection-thresholds` change takes
// effect for the next spawn / the next poll tick, no restart.
// `onSessionState` (D:14) feeds NotificationService's waiting-for-input
// trigger -- lazy/optional by construction on this feature's side, so this
// wiring is safe even before any session is ever spawned.
//
// D:17 triage (QC C-1): the same hook is now also the delivery-completion
// seam for renderer status surfaces. `SessionSinkManager.broadcastState` is
// per-session and attach-gated, and after D:17 pulled the terminal out of
// the bottom dock the workbench mounts at most ONE `TerminalView` (the
// drawer's) and none while minimized -- so the rail dots, the Agents badge,
// `AgentsNavigator` and the StatusBar session count received no
// `session:state` at all. `broadcastSessionStateToUnattachedViews` fills
// exactly the gap the sink leaves, skipping attached views so delivery
// stays exactly-once. This is the existing D:6 channel, not a new one, and
// `src/main/sessions/` stays untouched (RD d17 R5).
const sessionRegistry = new SessionRegistry({
  getSettings: () => settingsStore.get(),
  onSessionState: (session, state, meta) => {
    void notificationService.notifySessionState(session, state, meta)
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
  },
  onLaunchState: (id, launchStartup) => broadcastSessionLaunchState({ id, launchStartup })
})
const capabilityService = new AgentCapabilityService({
  cache: new CapabilityCache(join(app.getPath('userData'), 'agent-capabilities.json'))
})
const agentLaunchCoordinator = new AgentLaunchCoordinator({
  settingsStore,
  capabilityService,
  sessionRegistry
})
settingsStore.onChanged((settings) => {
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
// WatcherService (D:4) -- same live cfab-dir override convention as
// StoreReader. `onManualRefresh` drives the exact same clean-reload
// StoreReader already exposes for a branch switch (R6's
// `handleStoreReloaded`, R8's manual-refresh affordance). `onEntityInvalidate`
// is R7's per-event half of the same story -- D:3's exposed
// `invalidate(topic)` cache hook, called once per coalesced topic event
// (currently a no-op in practice, since StoreReader's reads are interim
// read-through/no-cache -- see cache.ts -- but the binding is real and
// exercised regardless of when a real cache lands behind it).
// `onCorrelationInput` now feeds SessionRegistry's last-activity
// correlation tap (D:6 R6) -- lazy/optional by construction on D:6's side,
// so this wiring is safe even before any session is ever spawned.
const watcherService = new WatcherService({
  getCfabDir: async () => resolveCfabDir(await settingsStore.get()),
  // R-H1 (d16-desktop-punch-list): the CLI-resolved project-root allow-list
  // source for `SourceWatcherManager`/`OpenFileWatcherManager` -- degrades
  // to an empty list (never widens to "allow everything") on a CLI failure.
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
        if (isTerminal(run.status)) {
          await notificationService.notifyRunTerminal(runId, run.status, run.test_status)
        } else if (isPaused(run) && run.testing_pause) {
          await notificationService.notifyRunPaused(runId, run.testing_pause)
        }
      })().catch((err: unknown) => {
        // eslint-disable-next-line no-console
        console.error('[notifications] run-lifecycle check failed:', err)
      })
    }
  },
  onEntityInvalidate: (topic) => {
    storeReader.invalidate(topic)
  },
  onManualRefresh: () => {
    void storeReader.handleStoreReloaded()
  },
  onWatchError: (err) => {
    // eslint-disable-next-line no-console
    console.error('[watch] error:', err)
  },
  onCorrelationInput: (input) => {
    sessionRegistry.correlateActivity(input)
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
// LayoutStore (D:7) -- persists Dockview layout blobs (just the reserved
// current-session auto-save slot now that the perspective system is gone)
// to a `layouts/` subdirectory of `userData`, separate from
// SettingsStore's/WindowManager's own files. `FALLBACK_LAYOUT` above is
// the shipped standard layout.
const layoutStore = new LayoutStore({ shippedDefault: FALLBACK_LAYOUT })
// SourceRootReader (D:13 R1 seam) -- the thin resolved-root-scoped fs
// mechanism the code-navigator/code-viewer call through `source.*`. Same
// live-settings convention as every other service above: a runtime
// cfab-dir override takes effect on the very next call.
const sourceRootReader = new SourceRootReader({
  getCfabDir: async () => resolveCfabDir(await settingsStore.get())
})
// diffArtifactLoader (D:13 R4) -- a plain function (mirrors the
// `main/store/loaders/*.ts` convention: `cfabDir` passed per call, not
// captured by a class), wrapped in the thin structural service shape
// `codeHandlers.ts` expects. Same live-settings convention as every reader
// above.
const diffArtifactLoaderService: DiffLoaderService = {
  loadArtifact: async (diffArtifactPath, runRef) =>
    loadDiffArtifact(resolveCfabDir(await settingsStore.get()), diffArtifactPath, runRef),
  reconstructFile: async (diffArtifactPath, filePath, runRef) =>
    reconstructDiffFile(resolveCfabDir(await settingsStore.get()), diffArtifactPath, filePath, runRef)
}

app.whenReady().then(async () => {
  // No application menu: the stock File/Edit/View/Window bar is chrome the
  // workbench doesn't use (all app affordances live in its own UI). Dev
  // keeps the menu's reload/devtools accelerators via WindowManager's
  // dev-only `before-input-event` shortcuts.
  Menu.setApplicationMenu(null)

  // Startup-timing affordance (R8): measured from `app` ready. No
  // synchronous heavy work runs on this boot path, and node-pty (a
  // declared-but-unloaded dependency until D:6, see R6) is never
  // `require`d here -- both are structural preconditions for the <3s
  // empty-shell budget, not something this timer enforces itself.
  const readyAt = Date.now()

  // Install the `app://` handler before any window is created/loaded --
  // ordering matters for the startup budget (R8) and R3's origin
  // plumbing (the renderer must never see anything but the app://
  // origin).
  registerAppProtocolHandler(rendererDir, async () => resolveCfabDir(await settingsStore.get()))

  // Wires the settings.* (R5), windows.* (R4), store.* (D:3), watch.*
  // (D:4), cli.* (D:5), sessions.*/session:ack (D:6), layout.* (D:7), and
  // notifications.* (D:14) handlers seeded by R2's registerHandlers.ts --
  // the single-sourced bridge is now fully live.
  registerIpcHandlers({
    settingsService: settingsStore,
    windowService: windowManager,
    storeReader,
    watcherService,
    cliService: cliInvoker,
    sessionService: sessionRegistry,
    agentLaunchService: agentLaunchCoordinator,
    layoutService: layoutStore,
    sourceReader: sourceRootReader,
    diffLoader: diffArtifactLoaderService,
    gitService,
    notificationService,
    systemService: setupService
  })

  // R5: the startup half of the manifest version-gate check (the other
  // half -- re-checking after `store:reloaded` -- is `StoreReader.
  // handleStoreReloaded`, called by D:4's `onManualRefresh` above and, once
  // it lands, by the branch-switch special case too). Never blocks window
  // creation and never throws -- `checkManifest` degrades to `absent` on
  // any failure.
  void storeReader.checkManifest().then((result) => {
    if (result.state !== 'supported') {
      // eslint-disable-next-line no-console
      console.warn(`[store] manifest check: ${result.state}`)
    }
  })

  // D:4 R1: start the always-on watch tree. Never blocks window creation --
  // a failure to start surfaces via `onWatchError` (degraded status),
  // never a thrown/rejected boot sequence.
  void watcherService.start().catch((err: unknown) => {
    // eslint-disable-next-line no-console
    console.error('[watch] failed to start:', err)
  })

  // `loadURL` resolves only once the page has loaded, so a `did-finish-load` listener added after it never fires.
  await windowManager.createWorkbench()
  console.log(`[startup] cold start to interactive: ${Date.now() - readyAt}ms`)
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

// D:6 R10 (locked D7), wired to the real UI by R-A1
// (d16-desktop-punch-list): live sessions do NOT survive app quit, and
// quitting with a live session prompts the user via the D:8 `ConfirmDialog`.
// `preventDefault()` defers the quit for as long as any session is
// non-`exited`; instead of the old dev-console stand-in, this now pushes
// `quit:requested` to the workbench renderer, which renders `ConfirmDialog`
// (`QuitConfirmDialog.tsx`). On confirm the renderer calls
// `app.confirmQuit()` (`appHandlers.ts`), which kills every session then
// re-issues `app.quit()` -- by then `hasAliveSessions()` is false, so this
// handler lets the second quit proceed. On cancel, nothing further happens
// and the app stays running.
app.on('before-quit', (event) => {
  if (!sessionRegistry.hasAliveSessions()) return
  const workbench = windowManager.getWindow('workbench')
  if (workbench && !workbench.isDestroyed() && !workbench.webContents.isDestroyed()) {
    // A live workbench renderer can host the ConfirmDialog -- defer the quit
    // and prompt (R-A1 happy path).
    event.preventDefault()
    workbench.webContents.send('quit:requested', {
      aliveSessionCount: sessionRegistry.aliveSessionCount()
    })
    return
  }
  // R-A1 destroyed-window guard (d16-desktop-punch-list triage): there is no
  // live workbench renderer to host the dialog. Calling `preventDefault()`
  // here would trap the app in an un-quittable state -- the exact
  // never-quittable class R-A1 exists to close -- reachable only in an
  // unusual window-lifecycle race (sessions still alive but the workbench
  // window already gone). Instead honor R-A1's "live sessions do NOT survive
  // app quit" invariant directly: best-effort kill every session
  // (`pty.kill()` dispatches its signal synchronously) and let this quit
  // proceed without preventing it.
  void sessionRegistry.killAll()
})
