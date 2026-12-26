// The knowledge store reads and CLI writes the knowledge hooks call; a refused write throws a CliCommandError.
import type {
  CodeMapTreeResponse,
  DocumentResponse,
  IntegrationDetail,
  IntegrationListResponse,
  Project,
  ProjectListResponse,
  StalenessResponse,
  SystemDocument,
  TestConfig,
  TestConfigView
} from '../../shared/types/knowledge'
import { unwrapCliResult } from '../cliError'

export function getProjects(): Promise<ProjectListResponse> {
  return window.cfab.store.getProjects()
}

export function getProject(projectId: string): Promise<Project | null> {
  return window.cfab.store.getProject(projectId)
}

export function getCodeMapTree(projectId: string): Promise<CodeMapTreeResponse | null> {
  return window.cfab.store.getCodeMapTree(projectId)
}

/** Preserves the port's hardcoded relative-path convention (`'overview.md'`/`'tech-stack.md'`/`'code-map'`) and the `exists:false` gate verbatim (RD R6/R2 Notes) -- `docPath` is passed straight through, never transformed here. */
export function getDocument(projectId: string, docPath: string): Promise<DocumentResponse> {
  return window.cfab.store.getDocument(projectId, docPath)
}

export function getSystemDocument(projectId: string, slug: string): Promise<SystemDocument | null> {
  return window.cfab.store.getSystemDocument(projectId, slug)
}

export function getIntegrations(): Promise<IntegrationListResponse> {
  return window.cfab.store.getIntegrations()
}

export function getIntegration(integrationId: string): Promise<IntegrationDetail | null> {
  return window.cfab.store.getIntegration(integrationId)
}

/**
 * The port's `getProjectStaleness` -- re-backed onto `store.getStaleness`
 * (a plain store read, D:10 finding: no CLI staleness verb exists, see
 * `StoreReader.getStaleness`'s doc comment) rather than the RD's originally
 * envisioned "CLI staleness query". Same `StalenessResponse` shape either
 * way; `useStaleness` (below) is what drops the 30s poll, not this call.
 */
export function getProjectStaleness(projectId: string): Promise<StalenessResponse | null> {
  return window.cfab.store.getStaleness(projectId)
}

export function getTestConfigView(projectId: string): Promise<TestConfigView> {
  return window.cfab.store.getTestConfigView(projectId)
}

export function getTestConfig(projectId: string): Promise<TestConfig | null> {
  return window.cfab.store.getTestConfig(projectId)
}

/** The token of the file the save wrote, from `extra.extra.token`; `null` sends the caller back to the next view's token. */
function savedToken(extra: Record<string, unknown> | undefined): string | null {
  const nested = extra?.extra
  if (typeof nested !== 'object' || nested === null) return null
  const token = (nested as Record<string, unknown>).token
  return typeof token === 'string' ? token : null
}

/** Saves through `testconfig set` with the base token, so a file changed on disk since it was read is never overwritten. */
export function updateTestConfig(projectId: string, config: TestConfig, baseToken?: string): Promise<{ token: string | null }> {
  return window.cfab.cli.mutate('testconfig set', { projectId, config, baseToken }).then((result) => {
    unwrapCliResult(result, 'testconfig set')
    return { token: savedToken(result.extra) }
  })
}
