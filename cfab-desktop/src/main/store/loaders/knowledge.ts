import type { Dirent } from 'node:fs'
import { readdir } from 'node:fs/promises'
import { basename, join } from 'node:path'
import type {
  CodeMapNode,
  CodeMapTreeResponse,
  ComponentInfo,
  DocumentResponse,
  Integration,
  IntegrationDetail,
  IntegrationListResponse,
  Project,
  ProjectListResponse,
  ProjectPathResolution,
  ProjectSummary,
  StalenessResponse,
  StalenessStatus,
  SystemDocument,
  SystemInfo,
  SystemStaleness,
  TestConfig,
  TestConfigTesting,
  TestConfigView
} from '@shared/types/knowledge'
import { asObject, asString } from '../../../shared/guards'
import { isNotIndexed } from '../../../shared/projectIndexState'
import type { DataResult } from '../../cli/envelope'
import type { CliFreshnessResult, ContextOverviewData, ContextStatusData } from '../../cli/contextTypes'
import { readArtifact } from '../readArtifact'
import { fileExists, readJsonFile } from '../storeIo'
import {
  integrationPath,
  integrationsIndexJsonPath,
  projectCodeMapDir,
  projectDir,
  projectDocPath,
  projectIndexJsonPath,
  projectSystemPath,
  projectTestConfigPath,
  projectsJsonPath
} from '../pathResolver'

// ---------------------------------------------------------------------
// Raw on-disk shapes (knowledge_service.py field-by-field reference).
// ---------------------------------------------------------------------

interface RawProjectSummaryEntry {
  id: string
  display_name: string
  path: string
  branch: string
  indexed_at?: string | null
  status: string
  git_commit?: string | null
  archived?: boolean
}

interface RawProjectsJson {
  projects?: RawProjectSummaryEntry[]
}

interface RawComponentInfo {
  name: string
  type: string
  technology: string
  description: string
}

interface RawSystemInfo {
  slug: string
  name: string
  description?: string
  entry_points?: string[]
}

interface RawProjectIndex {
  id: string
  name: string
  description?: string
  branch: string
  indexed_at?: string | null
  entry_point?: string
  overview?: string
  tech_stack?: string
  components?: RawComponentInfo[]
  systems?: RawSystemInfo[]
  files?: string[]
}

interface RawIntegrationEntry {
  id: string
  name: string
  description: string
  type: string
  projects: string[]
  documented_at?: string | null
  status: string
}

interface RawIntegrationsIndex {
  integrations?: RawIntegrationEntry[]
}

// ---------------------------------------------------------------------
// Projects
// ---------------------------------------------------------------------

export async function getProjects(cfabDir: string): Promise<ProjectListResponse> {
  const registry = await readJsonFile<RawProjectsJson>(projectsJsonPath(cfabDir))
  if (!registry) return { projects: [] }

  const projects: ProjectSummary[] = []
  for (const entry of registry.projects ?? []) {
    // Additive field (D:10): count `index.json` `components[]`. `0`/absent
    // is a valid value (the uniform-node-size fallback is D:10's concern);
    // this loader must map it explicitly, never let it silently default
    // (contract pin-7 discipline, extended -- see the RD's Wave 3 note).
    const index = await readJsonFile<RawProjectIndex>(projectIndexJsonPath(cfabDir, entry.id))
    const componentCount = index?.components?.length ?? 0

    projects.push({
      id: entry.id,
      display_name: entry.display_name,
      path: entry.path,
      branch: entry.branch,
      indexed_at: entry.indexed_at ?? null,
      status: entry.status,
      git_commit: entry.git_commit ?? null,
      component_count: componentCount,
      archived: entry.archived === true
    })
  }

  return { projects }
}

type ProjectPathFields = Pick<Project, 'path' | 'folder' | 'resolvedPath' | 'pathSource' | 'pathExists'>

export type ProjectPathLookup = (projectId: string) => Promise<ProjectPathResolution>

const UNRESOLVED_PATH_FIELDS: ProjectPathFields = {
  path: '',
  folder: '',
  resolvedPath: null,
  pathSource: 'unresolved',
  pathExists: false
}

/** Maps a CLI resolution onto `Project`'s path fields; `path` stays "resolved path or ''". */
export function projectPathFields(resolution: ProjectPathResolution): ProjectPathFields {
  const resolvedPath = resolution.path
  return {
    path: resolvedPath ?? '',
    folder: resolution.folder ?? (resolvedPath ? basename(resolvedPath) : ''),
    resolvedPath,
    pathSource: resolution.source ?? (resolvedPath ? '' : 'unresolved'),
    pathExists: resolvedPath !== null && resolution.exists
  }
}

/**
 * Full project detail. Where the source lives comes only from the CLI
 * resolver (`resolvePath`) -- the store's own `path` values are folder
 * names or stale machine paths. Internal callers that never show a path
 * omit `resolvePath` and skip the CLI spawn.
 */
export async function getProject(
  cfabDir: string,
  projectId: string,
  resolvePath?: ProjectPathLookup
): Promise<Project | null> {
  const project = await readProjectDetail(cfabDir, projectId)
  if (!project || !resolvePath) return project
  return { ...project, ...projectPathFields(await resolvePath(projectId)) }
}

async function readProjectDetail(cfabDir: string, projectId: string): Promise<Project | null> {
  const index = await readJsonFile<RawProjectIndex>(projectIndexJsonPath(cfabDir, projectId))

  if (index) {
    const components: ComponentInfo[] = (index.components ?? []).map((c) => ({
      name: c.name,
      type: c.type,
      technology: c.technology,
      description: c.description
    }))
    const systems: SystemInfo[] = (index.systems ?? []).map((s) => ({
      slug: s.slug,
      name: s.name,
      description: s.description ?? '',
      entry_points: s.entry_points ?? []
    }))

    return {
      id: index.id,
      name: index.name,
      description: index.description ?? '',
      ...UNRESOLVED_PATH_FIELDS,
      branch: index.branch,
      indexed_at: index.indexed_at ?? null,
      entry_point: index.entry_point ?? '',
      overview: index.overview ?? '',
      tech_stack: index.tech_stack ?? '',
      components,
      systems,
      files: index.files ?? []
    }
  }

  // Fallback: project registered in projects.json but not yet indexed
  // (mirrors knowledge_service.py's degrade-to-minimal-project path).
  const { projects } = await getProjects(cfabDir)
  const summary = projects.find((p) => p.id === projectId)
  if (!summary) return null

  return {
    id: summary.id,
    name: summary.display_name,
    description: `Project indexing ${summary.status}`,
    ...UNRESOLVED_PATH_FIELDS,
    branch: summary.branch,
    indexed_at: summary.indexed_at,
    entry_point: '',
    overview: '',
    tech_stack: '',
    components: [],
    systems: [],
    files: []
  }
}

// ---------------------------------------------------------------------
// Code-map tree (recursive directory walk; directories only, mirrors
// knowledge_service.py's _build_code_map_tree)
// ---------------------------------------------------------------------

async function buildCodeMapNode(baseDir: string, relativePath: string): Promise<CodeMapNode> {
  const currentPath = relativePath ? join(baseDir, relativePath) : baseDir
  const name = relativePath ? basename(currentPath) : 'code-map'
  const hasContent = await fileExists(join(currentPath, 'index.md'))
  const nodePath = relativePath ? `code-map/${relativePath}` : 'code-map'

  const children: CodeMapNode[] = []
  let entries: Dirent[] = []
  try {
    entries = await readdir(currentPath, { withFileTypes: true })
  } catch {
    entries = []
  }

  const dirNames = entries
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name)
    .sort()

  for (const childName of dirNames) {
    const childRelative = relativePath ? `${relativePath}/${childName}` : childName
    children.push(await buildCodeMapNode(baseDir, childRelative))
  }

  return { name, path: nodePath, has_content: hasContent, children }
}

export async function getCodeMapTree(
  cfabDir: string,
  projectId: string
): Promise<CodeMapTreeResponse | null> {
  const codeMapDir = projectCodeMapDir(cfabDir, projectId)
  if (!(await fileExists(codeMapDir))) return null

  const tree = await buildCodeMapNode(codeMapDir, '')
  return { project_id: projectId, tree }
}

// ---------------------------------------------------------------------
// Documents / systems
// ---------------------------------------------------------------------

export async function getDocument(
  cfabDir: string,
  projectId: string,
  docPath: string
): Promise<DocumentResponse> {
  const absolutePath = projectDocPath(cfabDir, projectId, docPath)
  if (absolutePath === null) {
    return { path: docPath, content: '', exists: false }
  }
  const result = await readArtifact(absolutePath)
  return { path: docPath, content: result.content, exists: result.exists }
}

export async function getSystemDocument(
  cfabDir: string,
  projectId: string,
  slug: string
): Promise<SystemDocument | null> {
  const project = await getProject(cfabDir, projectId)
  if (!project) return null

  const systemInfo = project.systems.find((s) => s.slug === slug)
  if (!systemInfo) return null

  const result = await readArtifact(projectSystemPath(cfabDir, projectId, slug))
  return {
    slug: systemInfo.slug,
    name: systemInfo.name,
    description: systemInfo.description,
    entry_points: systemInfo.entry_points,
    content: result.content
  }
}

// ---------------------------------------------------------------------
// Integrations
// ---------------------------------------------------------------------

export async function getIntegrations(cfabDir: string): Promise<IntegrationListResponse> {
  const index = await readJsonFile<RawIntegrationsIndex>(integrationsIndexJsonPath(cfabDir))
  if (!index) return { integrations: [] }

  const integrations: Integration[] = (index.integrations ?? []).map((i) => ({
    id: i.id,
    name: i.name,
    description: i.description,
    type: i.type,
    projects: i.projects,
    documented_at: i.documented_at ?? null,
    status: i.status
  }))

  return { integrations }
}

export async function getIntegration(
  cfabDir: string,
  integrationId: string
): Promise<IntegrationDetail | null> {
  const { integrations } = await getIntegrations(cfabDir)
  const info = integrations.find((i) => i.id === integrationId)
  if (!info) return null

  const result = await readArtifact(integrationPath(cfabDir, integrationId))
  return { ...info, content: result.content }
}

// ---------------------------------------------------------------------
// Test configuration
// ---------------------------------------------------------------------

const DEFAULT_TEST_CONFIG: TestConfig = {
  version: 1,
  lint: { enabled: true, instructions: '' },
  type_check: { enabled: true, instructions: '' },
  unit_tests: { enabled: true, instructions: '' },
  deploy: { enabled: false, instructions: '' },
  smoke_test: { enabled: false, instructions: '' },
  e2e: { enabled: false, instructions: '' },
  manual: { enabled: false, instructions: '' }
}

export async function getTestConfig(cfabDir: string, projectId: string): Promise<TestConfig | null> {
  if (!(await fileExists(projectDir(cfabDir, projectId)))) return null

  const config = await readJsonFile<TestConfig>(projectTestConfigPath(cfabDir, projectId))
  return config ?? { ...DEFAULT_TEST_CONFIG }
}

// ---------------------------------------------------------------------
// Staleness (D:10 finding, backed by a real CLI call as of R-C1,
// d16-desktop-punch-list -- see StoreReader.getStaleness's doc comment for
// the pre-R-C1 history). `context status` computes per-project
// commits-behind server-side (`views/freshness.py`); `context overview
// --with-staleness` computes per-SYSTEM entry-points-scoped git staleness.
// Two separate CLI spawns (no single verb returns both) -- acceptable for
// a project-overview-open read, never a poll (R6's `useStaleness` wires
// this onto a `useTopic` subscription, not an interval). Degrades to
// `status:'unknown'` + a populated `error` on ANY CLI failure (spawn
// error, timeout, parse error, unavailable verb) -- never a throw, same
// discipline as every other knowledge loader's "not found"/degraded shape.
// ---------------------------------------------------------------------

/** Maps the CLI's hyphenated per-project status onto the app's frozen `StalenessStatus` vocabulary (`up_to_date`/`stale`/`broken`/`unknown`). `behind` -> `stale` (the RD's own framing: "a lagging project surfaces `stale`"); `missing-repo`/`no-commit`/`error` -> `broken` (the source repo itself is unreachable/broken, distinct from merely being behind); anything unrecognized -> `unknown`. */
function mapProjectStatus(status: CliFreshnessResult['status']): StalenessStatus {
  switch (status) {
    case 'up-to-date':
      return 'up_to_date'
    case 'behind':
      return 'stale'
    case 'missing-repo':
    case 'no-commit':
    case 'error':
      return 'broken'
    case 'not-indexed':
      return 'not_indexed'
    default:
      return 'unknown'
  }
}

/** Same status vocabulary mapping, for a per-system `staleness.status` (`fresh`/`stale`/`unknown` -- the CLI's system-level enum has no `broken`, unlike the project-level one above). */
function mapSystemStatus(status: 'fresh' | 'stale' | 'unknown'): StalenessStatus {
  return status === 'fresh' ? 'up_to_date' : status
}

/** The CLI read behind the test-config view; `CliInvoker` satisfies it. */
export interface TestConfigViewSource {
  showTestConfig(projectId: string): Promise<DataResult<unknown>>
}

function unavailable(projectId: string, error: string): TestConfigView {
  return { project_id: projectId, state: 'unavailable', token: null, config: null, testing: null, error }
}

/** The CLI's own view of a project's test config, passed through; the desktop never derives the state itself. */
export async function getTestConfigView(projectId: string, source?: TestConfigViewSource): Promise<TestConfigView> {
  if (!source) return unavailable(projectId, 'No cfab CLI is available to read the test config')
  try {
    const result = await source.showTestConfig(projectId)
    const data = result.ok ? asObject(result.data) : null
    if (!data) return unavailable(projectId, result.message ?? `show test-config failed (${result.code ?? 'no data'})`)
    return {
      project_id: asString(data.project_id) ?? projectId,
      state: asString(data.state) ?? 'unavailable',
      token: asString(data.token),
      config: asObject(data.config) as TestConfig | null,
      testing: asObject(data.testing) as TestConfigTesting | null,
      error: asString(data.error)
    }
  } catch (err) {
    return unavailable(projectId, err instanceof Error ? err.message : String(err))
  }
}

/** Narrow structural seam `getStaleness` calls through -- satisfied by `CliInvoker` itself (`getContextStatus`/`getContextOverviewStaleness`), never imported directly (mirrors this whole loader module's `cfabDir`-per-call convention, no class import). */
export interface ContextStalenessSource {
  getContextStatus(): Promise<DataResult<ContextStatusData>>
  getContextOverviewStaleness(): Promise<DataResult<ContextOverviewData>>
}

export async function getStaleness(
  cfabDir: string,
  projectId: string,
  cliSource?: ContextStalenessSource
): Promise<StalenessResponse | null> {
  const project = await getProject(cfabDir, projectId)
  if (!project) return null

  const registryIndex = await readJsonFile<RawProjectsJson>(projectsJsonPath(cfabDir))
  const summary = registryIndex?.projects?.find((entry) => entry.id === projectId)
  const checkedAt = new Date().toISOString()

  // Answered from the registry so a pending project never reads "unknown" while the CLI is slow or absent.
  if (isNotIndexed(summary?.status)) {
    return {
      project_id: projectId,
      status: 'not_indexed',
      commits_behind: null,
      current_head: null,
      indexed_commit: null,
      stale_system_count: 0,
      total_system_count: project.systems.length,
      systems: [],
      error: null,
      checked_at: checkedAt
    }
  }

  const degraded = (error: string): StalenessResponse => ({
    project_id: projectId,
    status: 'unknown',
    commits_behind: null,
    current_head: null,
    indexed_commit: summary?.git_commit ?? null,
    stale_system_count: 0,
    total_system_count: project.systems.length,
    systems: [],
    error,
    checked_at: checkedAt
  })

  if (!cliSource) {
    return degraded('Live staleness comparison is not available in this context (no CLI source wired).')
  }

  const [statusResult, overviewResult] = await Promise.all([
    cliSource.getContextStatus(),
    cliSource.getContextOverviewStaleness()
  ])

  if (!statusResult.ok || !statusResult.data) {
    return degraded(statusResult.message ?? 'context status failed')
  }

  const freshness = statusResult.data.knowledge.projects.find((entry) => entry.project_id === projectId)
  if (!freshness) {
    // A project this app knows about (getProject succeeded) but the CLI's
    // own registry has no freshness entry for it (e.g. the project's
    // source root no longer resolves) -- degrade honestly rather than
    // fabricate a status.
    return degraded(`context status returned no freshness entry for project '${projectId}'`)
  }

  // Per-system enrichment is best-effort (a SEPARATE spawn, R-C1 Notes
  // above) -- a failure here never blocks the project-level status
  // `StalenessBadge` actually renders; it only means `systems: []`.
  const systems: SystemStaleness[] =
    overviewResult.ok && overviewResult.data
      ? overviewResult.data.systems
          .filter((system) => system.project_id === projectId && system.staleness)
          .map((system) => {
            const s = system.staleness!
            return {
              slug: system.slug,
              name: system.name,
              status: mapSystemStatus(s.status),
              indexed_commit: s.indexed,
              // The CLI's per-system staleness carries only a `changed_files`
              // COUNT, never a path list (contextTypes.ts's own doc
              // comment) -- `commits_behind` likewise has no system-level
              // equivalent. Both stay `null`/`[]`; only the project-level
              // fields below are commits-behind-precise.
              commits_behind: null,
              changed_entry_points: []
            }
          })
      : []

  return {
    project_id: projectId,
    status: mapProjectStatus(freshness.status),
    commits_behind: freshness.commits_behind,
    current_head: freshness.current_commit,
    indexed_commit: freshness.indexed_commit ?? summary?.git_commit ?? null,
    stale_system_count: systems.filter((s) => s.status === 'stale').length,
    total_system_count: project.systems.length,
    systems,
    error: null,
    checked_at: checkedAt
  }
}
