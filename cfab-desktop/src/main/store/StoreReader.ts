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
import type { ManifestCheckResult, ReadArtifactResult } from '@shared/ipc'
import * as knowledgeLoaders from './loaders/knowledge'
import * as planningLoaders from './loaders/planning'
import * as factoryLoaders from './loaders/factory'
import { readArtifact as readArtifactPrimitive } from './readArtifact'
import { isSafeRelativePath } from './readScope'
import { checkManifest } from './manifest'
import { type CliPathRunner, resolveSourceRoot as resolveSourceRootPrimitive } from './pathResolver'
import { StoreCache } from './cache'
import { join } from 'node:path'
import { readdir } from 'node:fs/promises'
import { kindOf, EVIDENCE_DIR } from '../../shared/runArtifacts'
import { featureDir } from './pathResolver'
import { isSafeSegment } from './safeSegment'
import { RoadmapReader, type RoadmapViewSource } from './roadmapReader'
import type { FeatureRoadmapItems, RoadmapListEntry, RoadmapLog, RoadmapRead, RoadmapView } from '@shared/types/roadmap'


export interface StoreReaderDeps {
  /** Resolves the current store root -- called fresh on every read (never
   * cached by this class) so a live `SettingsStore.set({cfabDirOverride})`
   * takes effect on the very next call, no restart needed. Async because it
   * ultimately reads through `SettingsStore.get()`. */
  getCfabDir: () => Promise<string>
  /** Injectable seam for `resolveSourceRoot`'s CLI spawn (RD R4) -- tests
   * and D:5's future CliInvoker can supply a replacement. */
  cliPathRunner?: CliPathRunner
  /** R-C1 (d16-desktop-punch-list): the `context status`/`context overview
   * --with-staleness` source `getStaleness` calls through -- `CliInvoker`
   * itself satisfies this structurally (`main/index.ts` wires it). Omitted
   * (e.g. a test harness with no CLI) degrades `getStaleness` to
   * `status:'unknown'`, same as before this requirement landed. */
  contextStalenessSource?: knowledgeLoaders.ContextStalenessSource
  /** The `show test-config` source behind `getTestConfigView`; `CliInvoker` satisfies it. */
  testConfigViewSource?: knowledgeLoaders.TestConfigViewSource
  /** The roadmap read views; `CliInvoker` satisfies it. Without one, every roadmap read is unavailable. */
  roadmapViewSource?: RoadmapViewSource
}

/**
 * The read-only orchestrating service (RD R1-R6, R8). Owns the three
 * domain loaders, the generic `readArtifact` primitive, the path resolver,
 * and the manifest gate. Every method is read-only -- no write API is
 * exposed anywhere on this class (locked D2); the reader is the eyes, not
 * the hands (D:5's CliInvoker owns every mutation).
 *
 * Read/query methods may run concurrently (RD R8) -- nothing here
 * serializes; only *mutating* CLI calls (D:5's) do that, and this class
 * never mutates.
 */
export class StoreReader {
  private readonly getCfabDir: () => Promise<string>
  private readonly cliPathRunner: CliPathRunner | undefined
  private readonly contextStalenessSource: knowledgeLoaders.ContextStalenessSource | undefined
  private readonly testConfigViewSource: knowledgeLoaders.TestConfigViewSource | undefined
  private readonly cache = new StoreCache()
  private readonly roadmapReader: RoadmapReader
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
  }

  private async cfabDir(): Promise<string> {
    return this.getCfabDir()
  }

  // ---------------------------------------------------------------------
  // Knowledge
  // ---------------------------------------------------------------------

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

  /**
   * D:10 finding (see this feature's own R-C1, d16-desktop-punch-list) --
   * the assumption that no `cfab` CLI verb computes real project
   * staleness was WRONG: `context status` computes per-project
   * commits-behind server-side, and `context overview --with-staleness`
   * computes per-system entry-points-scoped git staleness -- both already
   * shipped. `getStaleness` now routes through `contextStalenessSource`
   * (`CliInvoker`, wired by `main/index.ts`) rather than fabricating
   * `status:'unknown'` unconditionally; it still degrades honestly to
   * `unknown` + a populated `error` on any CLI failure, or when no source
   * is wired at all (e.g. a test harness). `useStaleness` (R6) still wires
   * this onto a `knowledge/{project}` `useTopic` subscription (never a
   * poll).
   */
  async getStaleness(projectId: string): Promise<StalenessResponse | null> {
    return knowledgeLoaders.getStaleness(await this.cfabDir(), projectId, this.contextStalenessSource)
  }

  // ---------------------------------------------------------------------
  // Planning
  // ---------------------------------------------------------------------

  async getEpics(filter?: EpicsFilter): Promise<EpicListResponse> {
    return planningLoaders.getEpics(await this.cfabDir(), filter)
  }

  async getEpic(slug: string): Promise<Epic | null> {
    return planningLoaders.getEpic(await this.cfabDir(), slug)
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
    return planningLoaders.getFeature(await this.cfabDir(), epicSlug, featureSlug)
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

  // ---------------------------------------------------------------------
  // Factory (read-only slice)
  // ---------------------------------------------------------------------

  async getRuns(filter?: RunsFilter): Promise<FactoryRunListResponse> {
    return factoryLoaders.getRuns(await this.cfabDir(), filter)
  }

  async getRun(runId: string): Promise<RunStateSnapshot | null> {
    return factoryLoaders.getRun(await this.cfabDir(), runId)
  }

  // ---------------------------------------------------------------------
  // Generic primitives
  // ---------------------------------------------------------------------

  /**
   * The generic `store.readArtifact` IPC channel backing. `relPath` is
   * untrusted renderer input over IPC -- validated by `isSafeRelativePath`
   * (R2) before ever touching the filesystem; a rejected path returns
   * `exists:false` exactly like a missing file (never a thrown/rejected
   * promise).
   */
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

  // ---------------------------------------------------------------------
  // Manifest gate (RD R5)
  // ---------------------------------------------------------------------

  /** Runs the R5 version gate against the current cfab-dir and remembers
   * the result for `getStoreStatus`. Call once on startup;
   * `handleStoreReloaded` re-runs it after a `store:reloaded` signal (D:4,
   * not yet wired -- see that method's doc). */
  async checkManifest(): Promise<ManifestCheckResult> {
    const result = await checkManifest(await this.cfabDir())
    this.lastManifestCheck = result
    return result
  }

  /** The last computed manifest state, running the check once (lazily) if
   * nothing has called `checkManifest`/`handleStoreReloaded` yet. This
   * backs the additional `store.getStoreStatus` convenience channel (RD
   * R5's "typed store-status/degraded-mode shape the shell can render"). */
  async getStoreStatus(): Promise<ManifestCheckResult> {
    if (this.lastManifestCheck) return this.lastManifestCheck
    return this.checkManifest()
  }

  // ---------------------------------------------------------------------
  // Cache (RD R6) -- watcher-only invalidation, never a TTL. Reads above
  // bypass the cache entirely today (the interim no-cache/read-through
  // decision -- see cache.ts); these are the clean hooks D:4 wires into,
  // and the one point (a branch-switch `store:reloaded`) that also
  // re-triggers the R5 manifest recheck.
  // ---------------------------------------------------------------------

  /** Invalidates one cached entity/topic -- the per-event hook D:4 wires into. */
  invalidate(key: string): void {
    this.cache.invalidate(key)
    this.roadmapReader.dropForTopic(key)
  }

  /** Discards the entire cache. */
  invalidateAll(): void {
    this.cache.invalidateAll()
    this.roadmapReader.dropAll()
  }

  /**
   * Handles the `store:reloaded` clean-reload signal (D:4's branch-switch
   * event). No emitter fires this yet -- D:4 doesn't exist -- this is the
   * method D:4 will call once it lands. Discards the entire cache (R6) and
   * re-runs the manifest version gate (R5), since a branch switch can land
   * on a store written by a different CLI version.
   */
  async handleStoreReloaded(): Promise<ManifestCheckResult> {
    this.cache.invalidateAll()
    this.roadmapReader.dropAll()
    return this.checkManifest()
  }
}
