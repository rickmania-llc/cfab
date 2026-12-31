import type { EntityRef } from '../shared/entity'
import type { FloorData } from '../shared/bots/columns'
import type { ChangedKnowledge } from '../shared/bots/desk'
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
  SessionSetupAnswer,
  PixelSize,
  SessionAttached,
  SessionSpawnArgs,
  SessionViewArgs,
  ReplayPiece,
  RunToReview,
  ProjectFile,
  SessionViewRole,
  Settings,
  SettingsPatch,
  BotAnswer,
  BotsPageNotes,
  EarlierBots,
  WorkRef,
  BotsView,
  EndFacts,
  EndResult,
  ReopenResult,
  TerminalFacts,
  TouchedFiles,
  ViewSeen,
  SourceSubscribeOptions,
  WorkbenchSessionState
} from '../shared/ipc'
import { IPC_CHANNELS } from '../shared/ipc'
import { appearanceToCssText, decodeAppearanceArg, DEFAULT_APPEARANCE } from '../shared/appearance'
import type { WatcherStatus } from '../shared/types/topics'
import type { FeatureRoadmapItems, RoadmapListEntry, RoadmapLog, RoadmapRead, RoadmapView } from '../shared/types/roadmap'
import type { TrailOf } from '../shared/backlogShapes'
import type { UsageView } from '../shared/usage'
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

// `window.cfab` is the only global added: no raw `ipcRenderer`. Members are thin invokes into `main/ipc` handlers.
const bridge: CfabBridge = {
  home: process.env.HOME ?? process.env.USERPROFILE ?? '',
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
    openCommandCenter: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.windowsOpenCommandCenter),
    openTerminalWindow: (sessionId: string): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.windowsOpenTerminalWindow, sessionId),
    showWork: (work: EntityRef): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.windowsShowWork, work),
    showFile: (file: ProjectFile): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.windowsShowFile, file),
    showBots: (view?: BotsView, id?: string): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.windowsShowBots, view, id)
  },
  store: {
    getProjects: (): Promise<ProjectListResponse> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetProjects),
    getProject: (id: string): Promise<Project | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetProject, id),
    getCodeMapTree: (projectId: string): Promise<CodeMapTreeResponse | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetCodeMapTree, projectId),
    getDocument: (projectId: string, docPath: string): Promise<DocumentResponse> =>
      ipcRenderer.invoke(IPC_CHANNELS.storeGetDocument, projectId, docPath),
    getFloor: (): Promise<FloorData> => ipcRenderer.invoke(IPC_CHANNELS.storeGetFloor),
    getKnowledgeChanges: (projectId: string): Promise<ChangedKnowledge[]> => ipcRenderer.invoke(IPC_CHANNELS.storeGetKnowledgeChanges, projectId),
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
  watch: {
    subscribe: (topic: string, opts?: SourceSubscribeOptions): Promise<string> =>
      ipcRenderer.invoke(IPC_CHANNELS.watchSubscribe, topic, opts),
    unsubscribe: (subscriptionId: string): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.watchUnsubscribe, subscriptionId),
    status: (): Promise<WatcherStatus> => ipcRenderer.invoke(IPC_CHANNELS.watchStatus),
    refresh: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.watchRefresh)
  },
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
    fileSize: (path: string): Promise<number | null> => ipcRenderer.invoke(IPC_CHANNELS.cliFileSize, path),
    configShow: (): Promise<ConfigShowResult> => ipcRenderer.invoke(IPC_CHANNELS.cliConfigShow),
    configSetRoots: (roots: string[]): Promise<CliResult> => ipcRenderer.invoke(IPC_CHANNELS.cliConfigSetRoots, roots),
    configSetOverride: (projectId: string, path: string): Promise<CliResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.cliConfigSetOverride, projectId, path)
  },
  sessions: {
    spawn: (args: SessionSpawnArgs): Promise<SessionInfo> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsSpawn, args),
    list: (): Promise<SessionInfo[]> => ipcRenderer.invoke(IPC_CHANNELS.sessionsList),
    listEnded: (): Promise<SessionInfo[]> => ipcRenderer.invoke(IPC_CHANNELS.sessionsListEnded),
    write: (id: string, data: string): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsWrite, id, data),
    // (cols, rows): swapped arguments silently transpose the terminal.
    resize: (id: string, cols: number, rows: number, px?: PixelSize, key?: string): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsResize, id, cols, rows, px, key),
    show: (id: string, key: string, seen: ViewSeen): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsShow, id, key, seen),
    focus: (id: string, focused: boolean): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsFocus, id, focused),
    takeControl: (id: string): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsTakeControl, id),
    setFacts: (facts: TerminalFacts): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsSetFacts, facts),
    endFacts: (ids: string[]): Promise<EndFacts[]> => ipcRenderer.invoke(IPC_CHANNELS.sessionsEndFacts, ids),
    end: (ids: string[]): Promise<EndResult[]> => ipcRenderer.invoke(IPC_CHANNELS.sessionsEnd, ids),
    reopen: (ids: string[], view?: SessionViewArgs): Promise<ReopenResult[]> => ipcRenderer.invoke(IPC_CHANNELS.sessionsReopen, ids, view),
    rename: (id: string, name: string | null): Promise<string | null> => ipcRenderer.invoke(IPC_CHANNELS.sessionsRename, id, name),
    dismiss: (ids: string[]): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsDismiss, ids),
    rest: (ids: string[]): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsRest, ids),
    answer: (id: string, requestId: string, answer: BotAnswer): Promise<string | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsAnswer, id, requestId, answer),
    reply: (id: string, text: string): Promise<string | null> => ipcRenderer.invoke(IPC_CHANNELS.sessionsReply, id, text),
    files: (id: string): Promise<TouchedFiles | null> => ipcRenderer.invoke(IPC_CHANNELS.sessionsFiles, id),
    indexShown: (id: string): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsIndexShown, id),
    relink: (id: string, work: WorkRef | null): Promise<string | null> => ipcRenderer.invoke(IPC_CHANNELS.sessionsRelink, id, work),
    earlier: (work: WorkRef, page?: number): Promise<EarlierBots> => ipcRenderer.invoke(IPC_CHANNELS.sessionsEarlier, work, page),
    handOver: (oldId: string, newId: string): Promise<string | null> => ipcRenderer.invoke(IPC_CHANNELS.sessionsHandOver, oldId, newId),
    pageNotes: (): Promise<BotsPageNotes> => ipcRenderer.invoke(IPC_CHANNELS.sessionsPageNotes),
    memory: (): Promise<Record<string, number>> => ipcRenderer.invoke(IPC_CHANNELS.sessionsMemory),
    remove: (id: string): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsRemove, id),
    getScrollback: (id: string): Promise<ReplayPiece[]> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsGetScrollback, id),
    attach: (id: string, role: SessionViewRole, view?: SessionViewArgs): Promise<SessionAttached> =>
      ipcRenderer.invoke(IPC_CHANNELS.sessionsAttach, id, role, view),
    detach: (id: string, key?: string): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionsDetach, id, key),
    ack: (id: string, n: number): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.sessionAck, id, n)
  },
  bots: {
    runsToReview: (): Promise<RunToReview[]> => ipcRenderer.invoke(IPC_CHANNELS.botsRunsToReview),
    dismissRun: (runId: string): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.botsDismissRun, runId),
    sinceLast: (): Promise<string | null> => ipcRenderer.invoke(IPC_CHANNELS.botsSinceLast),
    clearSince: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.botsClearSince)
  },
  layout: {
    save: (name: string, state: WorkbenchSessionState): Promise<void> =>
      ipcRenderer.invoke(IPC_CHANNELS.layoutSave, name, state),
    load: (name: string): Promise<WorkbenchSessionState> => ipcRenderer.invoke(IPC_CHANNELS.layoutLoad, name)
  },
  source: {
    listDir: (root: string, relPath: string): Promise<SourceEntry[] | null> =>
      ipcRenderer.invoke(IPC_CHANNELS.sourceListDir, root, relPath),
    readFile: (root: string, relPath: string): Promise<SourceFileReadResult> =>
      ipcRenderer.invoke(IPC_CHANNELS.sourceReadFile, root, relPath)
  },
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
  notifications: {
    list: (): Promise<NotificationRecord[]> => ipcRenderer.invoke(IPC_CHANNELS.notificationsList),
    markSeen: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.notificationsMarkSeen)
  },
  app: {
    confirmQuit: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.appConfirmQuit),
    cancelQuit: (): Promise<void> => ipcRenderer.invoke(IPC_CHANNELS.appCancelQuit)
  },
  sessionSetup: {
    get: (): Promise<SessionSetupAnswer> => ipcRenderer.invoke(IPC_CHANNELS.sessionSetupGet),
    turnOn: (): Promise<SessionSetupAnswer> => ipcRenderer.invoke(IPC_CHANNELS.sessionSetupTurnOn),
    turnOff: (): Promise<SessionSetupAnswer> => ipcRenderer.invoke(IPC_CHANNELS.sessionSetupTurnOff),
    setLeaveKey: (key: string): Promise<SessionSetupAnswer> => ipcRenderer.invoke(IPC_CHANNELS.sessionSetupSetLeaveKey, key)
  },
  system: {
    getInfo: (): Promise<SystemInfo> => ipcRenderer.invoke(IPC_CHANNELS.systemGetInfo),
    recheck: (): Promise<SystemInfo> => ipcRenderer.invoke(IPC_CHANNELS.systemRecheck),
    runSetup: (options?: RunSetupOptions): Promise<RunSetupResult> => ipcRenderer.invoke(IPC_CHANNELS.systemRunSetup, options)
  },
  backlog: {
    counts: () => ipcRenderer.invoke(IPC_CHANNELS.backlogCounts),
    list: (project: string) => ipcRenderer.invoke(IPC_CHANNELS.backlogList, project),
    item: (name: string) => ipcRenderer.invoke(IPC_CHANNELS.backlogItem, name),
    changes: (project: string, items: string[]) => ipcRenderer.invoke(IPC_CHANNELS.backlogChanges, project, items),
    trail: (of: TrailOf) => ipcRenderer.invoke(IPC_CHANNELS.backlogTrail, of),
    proposals: (project: string) => ipcRenderer.invoke(IPC_CHANNELS.backlogProposals, project),
    proposal: (project: string, id: string) => ipcRenderer.invoke(IPC_CHANNELS.backlogProposal, project, id),
    pastRuns: (project: string) => ipcRenderer.invoke(IPC_CHANNELS.backlogPastRuns, project)
  },
  usage: {
    get: (): Promise<UsageView> => ipcRenderer.invoke(IPC_CHANNELS.usageGet),
    refresh: (): Promise<UsageView> => ipcRenderer.invoke(IPC_CHANNELS.usageRefresh)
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
