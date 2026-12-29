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
} from '@shared/types/knowledge'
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
} from '@shared/types/planning'
import type { FactoryRunListResponse, RunsFilter, RunStateSnapshot } from '@shared/types/factory'
import type { ChangedKnowledge } from '@shared/bots/desk'
import type { FloorData } from '@shared/bots/columns'
import type { ManifestCheckResult, ReadArtifactResult } from '@shared/ipc'
import * as knowledgeLoaders from './loaders/knowledge'
import * as planningLoaders from './loaders/planning'
import * as factoryLoaders from './loaders/factory'
import { readArtifact as readArtifactPrimitive } from './readArtifact'
import { isSafeRelativePath } from './readScope'
import { checkManifest } from './manifest'
import { type CliPathRunner, resolveSourceRoot as resolveSourceRootPrimitive } from './pathResolver'
import { StoreCache } from './cache'
import { Floor } from './floor'
import { withFollowUps } from './followUps'
import { join } from 'node:path'
import { readdir } from 'node:fs/promises'
import { kindOf, EVIDENCE_DIR } from '../../shared/runArtifacts'
import { featureDir } from './pathResolver'
import { isSafeSegment } from './safeSegment'
import { RoadmapReader, type RoadmapViewSource } from './roadmapReader'
import type { FeatureRoadmapItems, RoadmapListEntry, RoadmapLog, RoadmapRead, RoadmapView } from '@shared/types/roadmap'


export interface StoreReaderDeps {
  /** Called on every read, so a cfab directory override applies without a restart. */
  getCfabDir: () => Promise<string>
  /** Replaces the CLI spawn behind `resolveSourceRoot`, for tests. */
  cliPathRunner?: CliPathRunner
  /** The CLI reads behind `getStaleness`; `CliInvoker` satisfies it. Without one, staleness is 'unknown'. */
  contextStalenessSource?: knowledgeLoaders.ContextStalenessSource
  /** The `show test-config` source behind `getTestConfigView`; `CliInvoker` satisfies it. */
  testConfigViewSource?: knowledgeLoaders.TestConfigViewSource
  /** The roadmap read views; `CliInvoker` satisfies it. Without one, every roadmap read is unavailable. */
  roadmapViewSource?: RoadmapViewSource
}

/** The read-only view of the store: nothing here writes, so reads may run concurrently. */
export class StoreReader {
  private readonly getCfabDir: () => Promise<string>
  private readonly cliPathRunner: CliPathRunner | undefined
  private readonly contextStalenessSource: knowledgeLoaders.ContextStalenessSource | undefined
  private readonly testConfigViewSource: knowledgeLoaders.TestConfigViewSource | undefined
  private readonly cache = new StoreCache()
  private readonly roadmapReader: RoadmapReader
  private readonly floor: Floor
  private lastManifestCheck: ManifestCheckResult | null = null

  constructor(deps: StoreReaderDeps) {
    this.getCfabDir = deps.getCfabDir
    this.cliPathRunner = deps.cliPathRunner
    this.contextStalenessSource = deps.contextStalenessSource
    this.testConfigViewSource = deps.testConfigViewSource
    this.roadmapReader = new RoadmapReader({
      getCfabDir: deps.getCfabDir,
      source: deps.roadmapViewSource,
      readRuns: (dir) => factoryLoaders.getRuns(dir)
    })
    this.floor = new Floor({
      cfabDir: deps.getCfabDir,
      epics: () => this.getEpics(),
      epic: (slug) => this.getEpic(slug),
      feature: (epic, slug) => this.getFeature(epic, slug),
      runs: () => this.getRuns()
    })
  }

  private async cfabDir(): Promise<string> {
    return this.getCfabDir()
  }

  async getProjects(): Promise<ProjectListResponse> {
    return knowledgeLoaders.getProjects(await this.cfabDir())
  }

  async getProject(id: string): Promise<Project | null> {
    return knowledgeLoaders.getProject(await this.cfabDir(), id, (projectId) => this.resolveSourceRoot(projectId))
  }

  async getCodeMapTree(projectId: string): Promise<CodeMapTreeResponse | null> {
    return knowledgeLoaders.getCodeMapTree(await this.cfabDir(), projectId)
  }

  async getDocument(projectId: string, docPath: string): Promise<DocumentResponse> {
    return knowledgeLoaders.getDocument(await this.cfabDir(), projectId, docPath)
  }

  async getSystemDocument(projectId: string, slug: string): Promise<SystemDocument | null> {
    return knowledgeLoaders.getSystemDocument(await this.cfabDir(), projectId, slug)
  }

  async getKnowledgeChanges(projectId: string): Promise<ChangedKnowledge[]> {
    return isSafeSegment(projectId) ? knowledgeLoaders.getKnowledgeChanges(await this.cfabDir(), projectId) : []
  }

  async getIntegrations(): Promise<IntegrationListResponse> {
    return knowledgeLoaders.getIntegrations(await this.cfabDir())
  }

  async getIntegration(id: string): Promise<IntegrationDetail | null> {
    return knowledgeLoaders.getIntegration(await this.cfabDir(), id)
  }

  async getTestConfig(projectId: string): Promise<TestConfig | null> {
    return knowledgeLoaders.getTestConfig(await this.cfabDir(), projectId)
  }

  async getTestConfigView(projectId: string): Promise<TestConfigView> {
    if (!isSafeSegment(projectId)) {
      return { project_id: String(projectId), state: 'unavailable', token: null, config: null, testing: null, error: 'Invalid project id' }
    }
    return knowledgeLoaders.getTestConfigView(projectId, this.testConfigViewSource)
  }

  async getStaleness(projectId: string): Promise<StalenessResponse | null> {
    return knowledgeLoaders.getStaleness(await this.cfabDir(), projectId, this.contextStalenessSource)
  }

  async getEpics(filter?: EpicsFilter): Promise<EpicListResponse> {
    return planningLoaders.getEpics(await this.cfabDir(), filter)
  }

  async getEpic(slug: string): Promise<Epic | null> {
    return planningLoaders.getEpic(await this.cfabDir(), slug)
  }

  /** Every feature with its column and what it needs next. */
  async getFloor(): Promise<FloorData> {
    return this.floor.read()
  }

  async getEpicExportData(slug: string): Promise<EpicSelectionData | null> {
    return planningLoaders.getEpicExportData(await this.cfabDir(), slug)
  }

  async getQuest(epicSlug: string, questSlug: string): Promise<Quest | null> {
    return planningLoaders.getQuest(await this.cfabDir(), epicSlug, questSlug)
  }

  async getGrail(epicSlug: string, questSlug: string): Promise<GrailDocument> {
    return planningLoaders.getGrail(await this.cfabDir(), epicSlug, questSlug)
  }

  async getShard(
    epicSlug: string,
    questSlug: string,
    shardSlug: string
  ): Promise<ShardDocument | null> {
    return planningLoaders.getShard(await this.cfabDir(), epicSlug, questSlug, shardSlug)
  }

  async getFeature(epicSlug: string, featureSlug: string): Promise<Feature | null> {
    const cfabDir = await this.cfabDir()
    const feature = await planningLoaders.getFeature(cfabDir, epicSlug, featureSlug)
    // Without its roadmaps a feature is still a feature.
    return feature && withFollowUps(this.roadmapReader, cfabDir, epicSlug, feature).catch(() => feature)
  }

  async getRD(epicSlug: string, featureSlug: string, rdSlug: string): Promise<DocumentContent> {
    return planningLoaders.getRD(await this.cfabDir(), epicSlug, featureSlug, rdSlug)
  }

  async getPlan(epicSlug: string, featureSlug: string, planSlug: string): Promise<DocumentContent> {
    return planningLoaders.getPlan(await this.cfabDir(), epicSlug, featureSlug, planSlug)
  }

  async getReport(
    epicSlug: string,
    featureSlug: string,
    runId: string,
    reportType: ReportType
  ): Promise<DocumentContent> {
    return planningLoaders.getReport(
      await this.cfabDir(),
      epicSlug,
      featureSlug,
      runId,
      reportType
    )
  }

  async getRoadmaps(): Promise<RoadmapRead<RoadmapListEntry[]>> {
    return this.roadmapReader.getRoadmaps()
  }

  async getRoadmap(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapView>> {
    return this.roadmapReader.getRoadmap(epicSlug, slug)
  }

  async getRoadmapLog(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapLog>> {
    return this.roadmapReader.getRoadmapLog(epicSlug, slug)
  }

  async getFeatureRoadmapItems(epicSlug: string, featureSlug: string): Promise<RoadmapRead<FeatureRoadmapItems>> {
    return this.roadmapReader.getFeatureRoadmapItems(epicSlug, featureSlug)
  }

  async getRuns(filter?: RunsFilter): Promise<FactoryRunListResponse> {
    return factoryLoaders.getRuns(await this.cfabDir(), filter)
  }

  async getRun(runId: string): Promise<RunStateSnapshot | null> {
    return factoryLoaders.getRun(await this.cfabDir(), runId)
  }

  /** `relPath` is untrusted renderer input; a rejected path reads the same as a missing file. */
  async readArtifact(relPath: string): Promise<ReadArtifactResult> {
    if (!isSafeRelativePath(relPath)) {
      return { path: relPath, content: '', exists: false }
    }
    const absolutePath = join(await this.cfabDir(), relPath)
    const result = await readArtifactPrimitive(absolutePath)
    return { path: relPath, content: result.content, exists: result.exists, mtime: result.mtime }
  }

  /** The run's recorded entry: run-state slugs first, then its plan path; there is no store-wide scan. */
  async getRunRecord(runId: string): Promise<RunRecord | null> {
    if (!isSafeSegment(runId)) return null
    return factoryLoaders.getRunRecord(await this.cfabDir(), runId)
  }

  /** Names a run's mirror holds, never reading a file's contents; each argument must be one safe path segment. */
  async listRunMirror(epicSlug: string, featureSlug: string, runId: string): Promise<RunMirrorEntry[]> {
    if (![epicSlug, featureSlug, runId].every(isSafeSegment)) return []
    const dir = join(featureDir(await this.cfabDir(), epicSlug, featureSlug), 'factory-runs', runId)
    try {
      const entries = await readdir(dir, { withFileTypes: true })
      const names = entries.flatMap((entry) => {
        if (entry.isFile()) return [entry.name]
        if (entry.isDirectory() && `${entry.name}/` === EVIDENCE_DIR) return [EVIDENCE_DIR]
        return []
      })
      return names.sort().map((name) => ({ name, kind: kindOf(name) }))
    } catch {
      return []
    }
  }

  // The CLI must look the project up in the store this reader serves, or a cfab directory override resolves nothing.
  async resolveSourceRoot(projectId: string): Promise<ProjectPathResolution> {
    return resolveSourceRootPrimitive(projectId, this.cliPathRunner, await this.cfabDir())
  }

  /** Checks the store's schema version and keeps the result for `getStoreStatus`. */
  async checkManifest(): Promise<ManifestCheckResult> {
    const result = await checkManifest(await this.cfabDir())
    this.lastManifestCheck = result
    return result
  }

  /** The last manifest check, running one if there is none yet. */
  async getStoreStatus(): Promise<ManifestCheckResult> {
    if (this.lastManifestCheck) return this.lastManifestCheck
    return this.checkManifest()
  }

  invalidate(key: string): void {
    this.cache.invalidate(key)
    this.roadmapReader.dropForTopic(key)
    this.floor.dropForTopic(key)
  }

  invalidateAll(): void {
    this.cache.invalidateAll()
    this.roadmapReader.dropAll()
    this.floor.dropAll()
  }

  /** A branch switch can land on a store written by another CLI version, so the manifest is checked again. */
  async handleStoreReloaded(): Promise<ManifestCheckResult> {
    this.cache.invalidateAll()
    this.roadmapReader.dropAll()
    this.floor.dropAll()
    return this.checkManifest()
  }
}
