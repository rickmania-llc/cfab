import { contextBridge, ipcRenderer, webFrame } from 'electron'
import type {
  AgentCapabilityResponse,
  AgentClient,
  AgentLaunchCommitArgs,
  AgentLaunchCommitResult,
  AgentLaunchPreparation,
  AgentLaunchPrepareArgs,
  AgentLaunchRequestResult,
  CapabilityScope,
  CfabBridge,
  CfabEventChannel,
  CfabEventPayload,
  ManifestCheckResult,
  NotificationRecord,
  ReadArtifactResult,
  SessionInfo,
  SessionSpawnArgs,
  SessionViewRole,
  Settings,
  SettingsPatch,
  SourceSubscribeOptions,
  WorkbenchSessionState
} from '../shared/ipc'
import { IPC_CHANNELS } from '../shared/ipc'
import { appearanceToCssText, decodeAppearanceArg, DEFAULT_APPEARANCE } from '../shared/appearance'
import type { WatcherStatus } from '../shared/types/topics'
import type { FeatureRoadmapItems, RoadmapListEntry, RoadmapLog, RoadmapRead, RoadmapView } from '../shared/types/roadmap'
import type { RunSetupOptions, RunSetupResult, SystemInfo } from '../shared/types/system'
import type {
  CodeMapTreeResponse,
  DocumentResponse,
  IntegrationDetail,
  IntegrationListResponse,
  Project,
  ProjectListResponse,
  ProjectPathResolution,
  StalenessResponse,
  SystemDocument,
  TestConfig,
  TestConfigView
} from '../shared/types/knowledge'
import type {
  DocumentContent,
  Epic,
  EpicListResponse,
  EpicSelectionData,
  EpicsFilter,
  Feature,
  GrailDocument,
  Quest,
  ReportType,
  RunMirrorEntry,
  RunRecord,
  ShardDocument
} from '../shared/types/planning'
import type {
  FactoryRunListResponse,
  RunsFilter,
  RunStateSnapshot
} from '../shared/types/factory'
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
} from '../shared/types/cli'
import type { DiffFileReconstruction, DiffLoadResult, SourceEntry, SourceFileReadResult } from '../shared/types/code'
import type {
  GitBlob,
  GitBranchList,
  GitChangeList,
  GitDrift,
  GitFileComparison,
  GitFileList,
  GitLineChangeResult,
  GitLineChangeTarget,
  GitPatch,
  GitRepoInfo
} from '../shared/types/git'

// Runs before any page script, so the first frame already has the saved theme instead of the Obsidian fallback.
const startupAppearance = decodeAppearanceArg(process.argv)
if (startupAppearance) {
  try {
    webFrame.insertCSS(appearanceToCssText(startupAppearance.appearance))
  } catch {
    // Only the flash prevention is lost; the renderer runtime still applies the theme.
  }
}

// The single bundled preload (RD R2). `window.cfab` is the ONLY global
// this file adds -- no ad-hoc `ipcRenderer`, no raw fs paths outside
// main-resolved roots. Everything the renderer can reach lives on this one
// object, typed against `src/shared/ipc.ts`.
const bridge: CfabBridge = {
  settings: {
    get: (): Promise<Settings> => ipcRenderer.invoke(IPC_CHANNELS.settingsGet),
    set: (patch: SettingsPatch): Promise<Settings> =>
      ipcRenderer.invoke(IPC_CHANNELS.settingsSet, patch)
  },
  appearance: {
    initial: startupAppearance ?? { revision: 0, appearance: DEFAULT_APPEARANCE }
  },
  agentLaunch: {
    prepare: (args: AgentLaunchPrepareArgs): Promise<AgentLaunchPreparation> =>
      ipcRenderer.invoke(IPC_CHANNELS.agentLaunchPrepare, args),
    capabilities: (args: { scope: CapabilityScope; client: AgentClient; refresh?: boolean }): Promise<AgentCapabilityResponse> =>
      ipcRenderer.invoke(IPC_CHANNELS.agentLaunchCapabilities, args),
    commit: (args: AgentLaunchCommitArgs): Promise<AgentLaunchCommitResult<SessionInfo>> =>
      ipcRenderer.invoke(IPC_CHANNELS.agentLaunchCommit, args),
    result: (launchRequestId: string): Promise<AgentLaunchRequestResult<SessionInfo>> =>
      ipcRenderer.invoke(IPC_CHANNELS.agentLaunchResult, launchRequestId),
    cancel: (launchRequestId: string): Promise<boolean> =>
      ipcRenderer.invoke(IPC_CHANNELS.agentLaunchCancel, launchRequestId),
    retryDefaultsSave: (args: { launchRequestId: string; expectedSettingsRevision: number }): Promise<{ status: 'saved'; settingsRevision: number }> =>
      ipcRenderer.invoke(IPC_CHANNELS.agentLaunchRetryDefaultsSave, args)
  },
  windows: {
    openCommandCenter: (sessionRef?: string): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.windowsOpenCommandCenter, sessionRef),
    openTerminalWindow: (sessionId: string): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.windowsOpenTerminalWindow, sessionId)
  },
  // store.* (D:3, this feature) -- backed by StoreReader's ipcMain.handle
  // registrations (storeHandlers.ts). Every method is a thin invoke
  // pass-through; no ad-hoc ipcRenderer calls, no direct fs access.
  store: {
    getProjects: (): Promise<ProjectListResponse> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetProjects),
    getProject: (id: string): Promise<Project | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetProject, id),
    // D:10 addition -- see `StoreApi`'s doc comment (`src/shared/ipc.ts`).
    getCodeMapTree: (projectId: string): Promise<CodeMapTreeResponse | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetCodeMapTree, projectId),
    getDocument: (projectId: string, docPath: string): Promise<DocumentResponse> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetDocument, projectId, docPath),
    getSystemDocument: (projectId: string, slug: string): Promise<SystemDocument | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetSystemDocument, projectId, slug),
    getIntegrations: (): Promise<IntegrationListResponse> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetIntegrations),
    getIntegration: (id: string): Promise<IntegrationDetail | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetIntegration, id),
    getTestConfig: (projectId: string): Promise<TestConfig | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetTestConfig, projectId),
    getTestConfigView: (projectId: string): Promise<TestConfigView> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetTestConfigView, projectId),
    getRoadmaps: (): Promise<RoadmapRead<RoadmapListEntry[]>> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetRoadmaps),
    getRoadmap: (epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapView>> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetRoadmap, epicSlug, slug),
    getRoadmapLog: (epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapLog>> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetRoadmapLog, epicSlug, slug),
    getFeatureRoadmapItems: (epicSlug: string, featureSlug: string): Promise<RoadmapRead<FeatureRoadmapItems>> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetFeatureRoadmapItems, epicSlug, featureSlug),
    getStaleness: (projectId: string): Promise<StalenessResponse | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetStaleness, projectId),
    getEpics: (filter?: EpicsFilter): Promise<EpicListResponse> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetEpics, filter),
    getEpic: (slug: string): Promise<Epic | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetEpic, slug),
    getEpicExportData: (slug: string): Promise<EpicSelectionData | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetEpicExportData, slug),
    getQuest: (epicSlug: string, questSlug: string): Promise<Quest | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetQuest, epicSlug, questSlug),
    // D:11 addition -- see `StoreApi`'s doc comment (`src/shared/ipc.ts`).
    getGrail: (epicSlug: string, questSlug: string): Promise<GrailDocument> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetGrail, epicSlug, questSlug),
    getShard: (epicSlug: string, questSlug: string, shardSlug: string): Promise<ShardDocument | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetShard, epicSlug, questSlug, shardSlug),
    getFeature: (epicSlug: string, featureSlug: string): Promise<Feature | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetFeature, epicSlug, featureSlug),
    getRD: (epicSlug: string, featureSlug: string, rdSlug: string): Promise<DocumentContent> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetRD, epicSlug, featureSlug, rdSlug),
    getPlan: (epicSlug: string, featureSlug: string, planSlug: string): Promise<DocumentContent> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetPlan, epicSlug, featureSlug, planSlug),
    getReport: (
      epicSlug: string,
      featureSlug: string,
      runId: string,
      reportType: ReportType
    ): Promise<DocumentContent> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetReport, epicSlug, featureSlug, runId, reportType),
    getRuns: (filter?: RunsFilter): Promise<FactoryRunListResponse> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetRuns, filter),
    getRun: (runId: string): Promise<RunStateSnapshot | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetRun, runId),
    readArtifact: (path: string): Promise<ReadArtifactResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeReadArtifact, path),
    getRunRecord: (runId: string): Promise<RunRecord | null> => ipcRenderer.invoke(IPC_CHANNELS.storeGetRunRecord, runId),
    listRunMirror: (epicSlug: string, featureSlug: string, runId: string): Promise<RunMirrorEntry[]> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeListRunMirror, epicSlug, featureSlug, runId),
    resolveSourceRoot: (projectId: string): Promise<ProjectPathResolution> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeResolveSourceRoot, projectId),
    getStoreStatus: (): Promise<ManifestCheckResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetStoreStatus)
  },
  // watch.* (RD d4-watcher-topics, R4/R8) -- backed by WatcherService's
  // ipcMain.handle registrations (watchHandlers.ts). Thin invoke
  // pass-throughs, same as every other bridge member.
  watch: {
    subscribe: (topic: string, opts?: SourceSubscribeOptions): Promise<string> =>
      ipcRenderer.invoke(IPC_CHANNELS.watchSubscribe, topic, opts),
    unsubscribe: (subscriptionId: string): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.watchUnsubscribe, subscriptionId),
    status: (): Promise<WatcherStatus> => ipcRenderer.invoke(IPC_CHANNELS.watchStatus),
    refresh: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.watchRefresh)
  },
  // cli.* (RD d5-cli-invoker, R5) -- backed by CliInvoker's ipcMain.handle
  // registrations (cliHandlers.ts). Thin invoke pass-throughs, same as
  // every other bridge member; the `cli:progress` push (R9) rides the
  // generic `events.on` mechanism below, not a dedicated method here.
  cli: {
    mutate: <V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): Promise<CliResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.cliMutate, verb, args),
    query: (q: string, opts?: CliQueryOpts): Promise<QueryResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.cliQuery, q, opts),
    listBranches: (): Promise<BranchInfo[]> => ipcRenderer.invoke(IPC_CHANNELS.cliListBranches),
    capabilities: (): Promise<VerbCapabilityMap> => ipcRenderer.invoke(IPC_CHANNELS.cliCapabilities),
    pickDirectory: (opts?: PickDirectoryOptions): Promise<string | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.cliPickDirectory, opts),
    pickSaveFile: (opts?: PickFileOptions): Promise<string | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.cliPickSaveFile, opts),
    pickOpenFile: (opts?: PickFileOptions): Promise<string | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.cliPickOpenFile, opts),
    configShow: (): Promise<ConfigShowResult> => ipcRenderer.invoke(IPC_CHANNELS.cliConfigShow),
    configSetRoots: (roots: string[]): Promise<CliResult> => ipcRenderer.invoke(IPC_CHANNELS.cliConfigSetRoots, roots),
    configSetOverride: (projectId: string, path: string): Promise<CliResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.cliConfigSetOverride, projectId, path)
  },
  // sessions.* (RD d6-session-core, R9) -- backed by SessionRegistry's
  // ipcMain.handle registrations (sessionHandlers.ts). Thin invoke
  // pass-throughs, same as every other bridge member; `session:data`/
  // `session:state` push rides the generic `events.on` mechanism below,
  // same as `cli:progress`.
  sessions: {
    spawn: (args: SessionSpawnArgs): Promise<SessionInfo> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsSpawn, args),
    list: (): Promise<SessionInfo[]> => ipcRenderer.invoke(IPC_CHANNELS.sessionsList),
    write: (id: string, data: string): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsWrite, id, data),
    // ARG ORDER PINNED: (cols, rows) -- see SessionsApi.resize's doc
    // comment. This pass-through never flips anything; the {rows,cols} ->
    // (cols,rows) adapter lives upstream, in the (not-yet-built) D:9 hook.
    resize: (id: string, cols: number, rows: number): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsResize, id, cols, rows),
    kill: (id: string): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsKill, id),
    remove: (id: string): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsRemove, id),
    getScrollback: (id: string): Promise<Uint8Array> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsGetScrollback, id),
    attach: (id: string, role: SessionViewRole): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsAttach, id, role),
    detach: (id: string): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsDetach, id),
    ack: (id: string, n: number): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionAck, id, n),
    killAll: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsKillAll)
  },
  // layout.* (RD d7-workbench-shell R5) -- backed by LayoutStore's
  // ipcMain.handle registrations (layoutHandlers.ts). Thin invoke
  // pass-throughs, same as every other bridge member.
  layout: {
    save: (name: string, state: WorkbenchSessionState): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.layoutSave, name, state),
    load: (name: string): Promise<WorkbenchSessionState> => ipcRenderer.invoke(IPC_CHANNELS.layoutLoad, name)
  },
  // source.* (RD d13-code-panels R1/R2 seam) -- backed by
  // `SourceRootReader`'s `ipcMain.handle` registrations (`codeHandlers.ts`).
  // Thin invoke pass-through, same as every other bridge member.
  source: {
    listDir: (root: string, relPath: string): Promise<SourceEntry[] | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.sourceListDir, root, relPath),
    readFile: (root: string, relPath: string): Promise<SourceFileReadResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.sourceReadFile, root, relPath)
  },
  // diff.* (RD d13-code-panels R4) -- backed by `diffArtifactLoader.ts`'s
  // `ipcMain.handle` registration (`codeHandlers.ts`). Thin invoke
  // pass-through, same as every other bridge member.
  diff: {
    loadArtifact: (diffArtifactPath: string, runRef?: string): Promise<DiffLoadResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.diffLoadArtifact, diffArtifactPath, runRef),
    reconstructFile: (diffArtifactPath: string, filePath: string, runRef?: string): Promise<DiffFileReconstruction> =>
      ipcRenderer.invoke(IPC_CHANNELS.diffReconstructFile, diffArtifactPath, filePath, runRef)
  },
  git: {
    repoInfo: (root: string): Promise<GitRepoInfo> => ipcRenderer.invoke(IPC_CHANNELS.gitRepoInfo, root),
    status: (root: string): Promise<GitChangeList> => ipcRenderer.invoke(IPC_CHANNELS.gitStatus, root),
    listBranches: (root: string, base?: string): Promise<GitBranchList> =>
      ipcRenderer.invoke(IPC_CHANNELS.gitListBranches, root, base),
    compare: (root: string, base: string, head: string): Promise<GitChangeList> =>
      ipcRenderer.invoke(IPC_CHANNELS.gitCompare, root, base, head),
    compareFile: (root: string, base: string, head: string, relPath: string, oldRelPath?: string): Promise<GitFileComparison> =>
      ipcRenderer.invoke(IPC_CHANNELS.gitCompareFile, root, base, head, relPath, oldRelPath),
    readBlob: (root: string, ref: string, relPath: string): Promise<GitBlob> =>
      ipcRenderer.invoke(IPC_CHANNELS.gitReadBlob, root, ref, relPath),
    listTreeDir: (root: string, ref: string, relPath: string): Promise<SourceEntry[] | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.gitListTreeDir, root, ref, relPath),
    listFiles: (root: string, ref?: string): Promise<GitFileList> => ipcRenderer.invoke(IPC_CHANNELS.gitListFiles, root, ref),
    patch: (root: string, base: string, head: string): Promise<GitPatch> =>
      ipcRenderer.invoke(IPC_CHANNELS.gitPatch, root, base, head),
    lineChanges: (root: string, relPath: string, target?: GitLineChangeTarget): Promise<GitLineChangeResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.gitLineChanges, root, relPath, target),
    drift: (root: string, commit: string, branch: string): Promise<GitDrift> =>
      ipcRenderer.invoke(IPC_CHANNELS.gitDrift, root, commit, branch)
  },
  // notifications.* (RD d14-ambient-layer R3) -- backed by
  // NotificationService's ipcMain.handle registrations
  // (notificationHandlers.ts). Thin invoke pass-throughs, same as every
  // other bridge member; `notification:fired`/`notification:navigate` push
  // ride the generic `events.on` mechanism below, same as `cli:progress`.
  notifications: {
    list: (): Promise<NotificationRecord[]> => ipcRenderer.invoke(IPC_CHANNELS.notificationsList),
    markSeen: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.notificationsMarkSeen)
  },
  // app.* (R-A1, d16-desktop-punch-list) -- the quit-confirm round-trip's
  // one invoke channel. `quit:requested` (main->renderer) rides the
  // generic `events.on` mechanism below, same as `cli:progress`.
  app: {
    confirmQuit: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.appConfirmQuit)
  },
  // `system:changed` rides the generic `events.on` below.
  system: {
    getInfo: (): Promise<SystemInfo> => ipcRenderer.invoke(IPC_CHANNELS.systemGetInfo),
    recheck: (): Promise<SystemInfo> => ipcRenderer.invoke(IPC_CHANNELS.systemRecheck),
    runSetup: (options?: RunSetupOptions): Promise<RunSetupResult> => ipcRenderer.invoke(IPC_CHANNELS.systemRunSetup, options)
  },
  events: {
    on<Channel extends CfabEventChannel>(
      channel: Channel,
      listener: (payload: CfabEventPayload<Channel>) => void
    ): () => void {
      const wrapped = (_event: Electron.IpcRendererEvent, payload: CfabEventPayload<Channel>): void =>
        listener(payload)
      ipcRenderer.on(channel, wrapped)
      return () => ipcRenderer.removeListener(channel, wrapped)
    }
  }
}

contextBridge.exposeInMainWorld('cfab', bridge)
