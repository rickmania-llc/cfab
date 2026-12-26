import { ipcMain } from 'electron'
import { IPC_CHANNELS, type ManifestCheckResult, type ReadArtifactResult } from '../../shared/ipc'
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
} from '../../shared/types/planning'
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
} from '../../shared/types/knowledge'
import type {
  FactoryRunListResponse,
  RunsFilter,
  RunStateSnapshot
} from '../../shared/types/factory'
import type { FeatureRoadmapItems, RoadmapListEntry, RoadmapLog, RoadmapRead, RoadmapView } from '../../shared/types/roadmap'

// Structural interface (mirrors D:2's registerHandlers.ts pattern) rather
// than a concrete `StoreReader` import -- this module only ever reaches
// for the 14 methods the `store.*` channels back, never StoreReader's
// other public members (invalidate/invalidateAll/checkManifest/...).
export interface StoreReaderService {
  getProjects(): Promise<ProjectListResponse>
  getProject(id: string): Promise<Project | null>
  // D:10 addition -- see `StoreApi`'s doc comment (`src/shared/ipc.ts`) for
  // why these six weren't already registered.
  getCodeMapTree(projectId: string): Promise<CodeMapTreeResponse | null>
  getDocument(projectId: string, docPath: string): Promise<DocumentResponse>
  getSystemDocument(projectId: string, slug: string): Promise<SystemDocument | null>
  getIntegrations(): Promise<IntegrationListResponse>
  getIntegration(id: string): Promise<IntegrationDetail | null>
  getTestConfig(projectId: string): Promise<TestConfig | null>
  getTestConfigView(projectId: string): Promise<TestConfigView>
  getRoadmaps(): Promise<RoadmapRead<RoadmapListEntry[]>>
  getRoadmap(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapView>>
  getRoadmapLog(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapLog>>
  getFeatureRoadmapItems(epicSlug: string, featureSlug: string): Promise<RoadmapRead<FeatureRoadmapItems>>
  getStaleness(projectId: string): Promise<StalenessResponse | null>
  getEpics(filter?: EpicsFilter): Promise<EpicListResponse>
  getEpic(slug: string): Promise<Epic | null>
  getEpicExportData(slug: string): Promise<EpicSelectionData | null>
  getQuest(epicSlug: string, questSlug: string): Promise<Quest | null>
  // D:11 addition -- see `StoreApi`'s doc comment (`src/shared/ipc.ts`) for
  // why these two weren't already registered.
  getGrail(epicSlug: string, questSlug: string): Promise<GrailDocument>
  getShard(epicSlug: string, questSlug: string, shardSlug: string): Promise<ShardDocument | null>
  getFeature(epicSlug: string, featureSlug: string): Promise<Feature | null>
  getRD(epicSlug: string, featureSlug: string, rdSlug: string): Promise<DocumentContent>
  getPlan(epicSlug: string, featureSlug: string, planSlug: string): Promise<DocumentContent>
  getReport(
    epicSlug: string,
    featureSlug: string,
    runId: string,
    reportType: ReportType
  ): Promise<DocumentContent>
  getRuns(filter?: RunsFilter): Promise<FactoryRunListResponse>
  getRun(runId: string): Promise<RunStateSnapshot | null>
  readArtifact(path: string): Promise<ReadArtifactResult>
  listRunMirror(epicSlug: string, featureSlug: string, runId: string): Promise<RunMirrorEntry[]>
  getRunRecord(runId: string): Promise<RunRecord | null>
  resolveSourceRoot(projectId: string): Promise<ProjectPathResolution>
  getStoreStatus(): Promise<ManifestCheckResult>
}

export interface RegisterStoreIpcHandlersDeps {
  storeReader: StoreReaderService
}

/**
 * Runs `fn`, returning `fallback` instead of letting a rejection reach
 * `ipcMain` (RD R8 -- "every channel is resilient... never a thrown crash
 * that takes down main"). The loaders underneath already catch their own
 * I/O errors and degrade to a typed empty/`exists:false` result on their
 * own -- this is defense-in-depth for the one layer above them (a
 * programmer error in a loader, an unexpected exception type, etc.).
 */
async function safe<T>(fallback: T, fn: () => Promise<T>): Promise<T> {
  try {
    return await fn()
  } catch (err) {
    // eslint-disable-next-line no-console
    console.error('[store] IPC handler failed, returning fallback:', err)
    return fallback
  }
}

/**
 * Registers `ipcMain.handle` for all 13 `store.*` channels of the RD's API
 * Surface table, plus the `getStoreStatus` convenience channel (R5) -- all
 * delegating to `StoreReader`, typed against the single-sourced
 * `src/shared/ipc.ts` schema. Called from `registerIpcHandlers`
 * (`registerHandlers.ts`), alongside `settings.*`/`windows.*`.
 */
export function registerStoreIpcHandlers(deps: RegisterStoreIpcHandlersDeps): void {
  const { storeReader } = deps

  ipcMain.handle(IPC_CHANNELS.storeGetProjects, () =>
    safe({ projects: [] }, () => storeReader.getProjects())
  )

  ipcMain.handle(IPC_CHANNELS.storeGetProject, (_event, id: string) =>
    safe(null, () => storeReader.getProject(id))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetCodeMapTree, (_event, projectId: string) =>
    safe(null, () => storeReader.getCodeMapTree(projectId))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetDocument, (_event, projectId: string, docPath: string) =>
    safe({ path: docPath, content: '', exists: false }, () =>
      storeReader.getDocument(projectId, docPath)
    )
  )

  ipcMain.handle(IPC_CHANNELS.storeGetSystemDocument, (_event, projectId: string, slug: string) =>
    safe(null, () => storeReader.getSystemDocument(projectId, slug))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetIntegrations, () =>
    safe({ integrations: [] }, () => storeReader.getIntegrations())
  )

  ipcMain.handle(IPC_CHANNELS.storeGetIntegration, (_event, id: string) =>
    safe(null, () => storeReader.getIntegration(id))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetTestConfig, (_event, projectId: string) =>
    safe(null, () => storeReader.getTestConfig(projectId))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetTestConfigView, (_event, projectId: string) =>
    safe<TestConfigView>(
      { project_id: String(projectId), state: 'unavailable', token: null, config: null, testing: null, error: 'Reading the test config failed' },
      () => storeReader.getTestConfigView(projectId)
    )
  )

  const roadmapFailed = { state: 'error', message: 'Reading the roadmap failed' } as const

  ipcMain.handle(IPC_CHANNELS.storeGetRoadmaps, () =>
    safe<RoadmapRead<RoadmapListEntry[]>>(roadmapFailed, () => storeReader.getRoadmaps())
  )

  ipcMain.handle(IPC_CHANNELS.storeGetRoadmap, (_event, epicSlug: string, slug: string) =>
    safe<RoadmapRead<RoadmapView>>(roadmapFailed, () => storeReader.getRoadmap(epicSlug, slug))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetRoadmapLog, (_event, epicSlug: string, slug: string) =>
    safe<RoadmapRead<RoadmapLog>>(roadmapFailed, () => storeReader.getRoadmapLog(epicSlug, slug))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetFeatureRoadmapItems, (_event, epicSlug: string, featureSlug: string) =>
    safe<RoadmapRead<FeatureRoadmapItems>>(roadmapFailed, () => storeReader.getFeatureRoadmapItems(epicSlug, featureSlug))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetStaleness, (_event, projectId: string) =>
    safe(null, () => storeReader.getStaleness(projectId))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetEpics, (_event, filter?: EpicsFilter) =>
    safe({ epics: [] }, () => storeReader.getEpics(filter))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetEpic, (_event, slug: string) =>
    safe(null, () => storeReader.getEpic(slug))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetEpicExportData, (_event, slug: string) =>
    safe(null, () => storeReader.getEpicExportData(slug))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetQuest, (_event, epicSlug: string, questSlug: string) =>
    safe(null, () => storeReader.getQuest(epicSlug, questSlug))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetGrail, (_event, epicSlug: string, questSlug: string) =>
    safe({ quest_slug: questSlug, content: '', exists: false }, () =>
      storeReader.getGrail(epicSlug, questSlug)
    )
  )

  ipcMain.handle(
    IPC_CHANNELS.storeGetShard,
    (_event, epicSlug: string, questSlug: string, shardSlug: string) =>
      safe(null, () => storeReader.getShard(epicSlug, questSlug, shardSlug))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetFeature, (_event, epicSlug: string, featureSlug: string) =>
    safe(null, () => storeReader.getFeature(epicSlug, featureSlug))
  )

  ipcMain.handle(
    IPC_CHANNELS.storeGetRD,
    (_event, epicSlug: string, featureSlug: string, rdSlug: string) =>
      safe({ path: rdSlug, content: '', exists: false }, () =>
        storeReader.getRD(epicSlug, featureSlug, rdSlug)
      )
  )

  ipcMain.handle(
    IPC_CHANNELS.storeGetPlan,
    (_event, epicSlug: string, featureSlug: string, planSlug: string) =>
      safe({ path: planSlug, content: '', exists: false }, () =>
        storeReader.getPlan(epicSlug, featureSlug, planSlug)
      )
  )

  ipcMain.handle(
    IPC_CHANNELS.storeGetReport,
    (_event, epicSlug: string, featureSlug: string, runId: string, reportType: ReportType) =>
      safe({ path: '', content: '', exists: false }, () =>
        storeReader.getReport(epicSlug, featureSlug, runId, reportType)
      )
  )

  ipcMain.handle(IPC_CHANNELS.storeGetRuns, (_event, filter?: RunsFilter) =>
    safe({ runs: [] }, () => storeReader.getRuns(filter))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetRun, (_event, runId: string) =>
    safe(null, () => storeReader.getRun(runId))
  )

  ipcMain.handle(IPC_CHANNELS.storeReadArtifact, (_event, path: string) =>
    safe({ path, content: '', exists: false }, () => storeReader.readArtifact(path))
  )

  ipcMain.handle(IPC_CHANNELS.storeGetRunRecord, (_event, runId: string) =>
    safe(null, () => storeReader.getRunRecord(runId))
  )

  ipcMain.handle(IPC_CHANNELS.storeListRunMirror, (_event, epicSlug: string, featureSlug: string, runId: string) =>
    safe([], () => storeReader.listRunMirror(epicSlug, featureSlug, runId))
  )

  ipcMain.handle(IPC_CHANNELS.storeResolveSourceRoot, (_event, projectId: string) =>
    safe({ project_id: projectId, path: '', branch: '', exists: false }, () =>
      storeReader.resolveSourceRoot(projectId)
    )
  )

  ipcMain.handle(IPC_CHANNELS.storeGetStoreStatus, () =>
    safe<ManifestCheckResult>({ state: 'absent', manifest: null }, () =>
      storeReader.getStoreStatus()
    )
  )
}
