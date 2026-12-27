import { isAbsolute, join } from 'node:path'
import { spawnCfab } from '../cli/spawn'
import type { ReportType } from '@shared/types/planning'
import type { ProjectPathResolution } from '@shared/types/knowledge'

// Paths inside the store. These helpers only join names; nothing is read.

export function planningDir(cfabDir: string): string {
  return join(cfabDir, 'planning')
}

export function knowledgeDir(cfabDir: string): string {
  return join(cfabDir, 'knowledge')
}

export function factoryRunsDir(cfabDir: string): string {
  return join(cfabDir, 'factory', 'runs')
}

export function manifestJsonPath(cfabDir: string): string {
  return join(cfabDir, 'manifest.json')
}

export function epicsJsonPath(cfabDir: string): string {
  return join(planningDir(cfabDir), 'epics.json')
}

export function epicDir(cfabDir: string, epicSlug: string): string {
  return join(planningDir(cfabDir), 'epics', epicSlug)
}

export function epicJsonPath(cfabDir: string, epicSlug: string): string {
  return join(epicDir(cfabDir, epicSlug), 'epic.json')
}

export function epicDescriptionPath(cfabDir: string, epicSlug: string): string {
  return join(epicDir(cfabDir, epicSlug), 'description.md')
}

export function questDir(cfabDir: string, epicSlug: string, questSlug: string): string {
  return join(epicDir(cfabDir, epicSlug), 'quests', questSlug)
}

export function questJsonPath(cfabDir: string, epicSlug: string, questSlug: string): string {
  return join(questDir(cfabDir, epicSlug, questSlug), 'quest.json')
}

export function questGoalPath(cfabDir: string, epicSlug: string, questSlug: string): string {
  return join(questDir(cfabDir, epicSlug, questSlug), 'goal.md')
}

export function questGrailPath(cfabDir: string, epicSlug: string, questSlug: string): string {
  return join(questDir(cfabDir, epicSlug, questSlug), 'grail.md')
}

export function questShardPath(
  cfabDir: string,
  epicSlug: string,
  questSlug: string,
  shardSlug: string
): string {
  return join(questDir(cfabDir, epicSlug, questSlug), 'shards', `${shardSlug}.md`)
}

export function featureDir(cfabDir: string, epicSlug: string, featureSlug: string): string {
  return join(epicDir(cfabDir, epicSlug), 'features', featureSlug)
}

export function featureJsonPath(cfabDir: string, epicSlug: string, featureSlug: string): string {
  return join(featureDir(cfabDir, epicSlug, featureSlug), 'feature.json')
}

export function featureFrdPath(cfabDir: string, epicSlug: string, featureSlug: string): string {
  return join(featureDir(cfabDir, epicSlug, featureSlug), 'frd.md')
}

export function rdPath(
  cfabDir: string,
  epicSlug: string,
  featureSlug: string,
  rdSlug: string
): string {
  return join(featureDir(cfabDir, epicSlug, featureSlug), 'rds', `${rdSlug}.md`)
}

export function planPath(
  cfabDir: string,
  epicSlug: string,
  featureSlug: string,
  planSlug: string
): string {
  return join(featureDir(cfabDir, epicSlug, featureSlug), 'plans', `${planSlug}.md`)
}

// The names the factory's reports are recorded under in a feature's `factory-runs/{run_id}/`.
const REPORT_FILENAMES: Record<ReportType, string> = {
  'qc-report': 'qc-report.md',
  'triage-report': 'triage-report.md',
  e2e: 'e2e.md',
  diff: 'DIFF.md'
}

export function reportPath(
  cfabDir: string,
  epicSlug: string,
  featureSlug: string,
  runId: string,
  reportType: ReportType
): string {
  return join(
    featureDir(cfabDir, epicSlug, featureSlug),
    'factory-runs',
    runId,
    REPORT_FILENAMES[reportType]
  )
}

export function projectsJsonPath(cfabDir: string): string {
  return join(knowledgeDir(cfabDir), 'projects.json')
}

export function projectDir(cfabDir: string, projectId: string): string {
  return join(knowledgeDir(cfabDir), 'projects', projectId)
}

export function projectIndexJsonPath(cfabDir: string, projectId: string): string {
  return join(projectDir(cfabDir, projectId), 'index.json')
}

export function projectTestConfigPath(cfabDir: string, projectId: string): string {
  return join(projectDir(cfabDir, projectId), 'test-config.json')
}

export function projectCodeMapDir(cfabDir: string, projectId: string): string {
  return join(projectDir(cfabDir, projectId), 'code-map')
}

export function projectSystemPath(cfabDir: string, projectId: string, slug: string): string {
  return join(projectDir(cfabDir, projectId), 'systems', `${slug}.md`)
}

/**
 * Strips leading slashes and maps a directory to its `index.md`. Returns null for any path containing `..`, which
 * callers treat as a missing document.
 */
export function projectDocRelativePath(docPath: string): string | null {
  const stripped = docPath.replace(/^\/+/, '')
  if (stripped.includes('..')) return null
  return stripped.endsWith('.md') ? stripped : `${stripped}/index.md`
}

export function projectDocPath(cfabDir: string, projectId: string, docPath: string): string | null {
  const relative = projectDocRelativePath(docPath)
  if (relative === null) return null
  return join(projectDir(cfabDir, projectId), relative)
}

export function integrationsIndexJsonPath(cfabDir: string): string {
  return join(knowledgeDir(cfabDir), 'integrations', 'index.json')
}

export function integrationPath(cfabDir: string, integrationId: string): string {
  return join(knowledgeDir(cfabDir), 'integrations', `${integrationId}.md`)
}

export function runDir(cfabDir: string, runId: string): string {
  return join(factoryRunsDir(cfabDir), runId)
}

export function runStateJsonPath(cfabDir: string, runId: string): string {
  return join(runDir(cfabDir, runId), 'run-state.json')
}

export function runDiffHtmlPath(cfabDir: string, runId: string): string {
  return join(runDir(cfabDir, runId), 'diff.html')
}

export function runQcReportPath(cfabDir: string, runId: string): string {
  return join(runDir(cfabDir, runId), 'qc-report.md')
}

export function runTriageReportPath(cfabDir: string, runId: string): string {
  return join(runDir(cfabDir, runId), 'triage-report.md')
}

export function runE2ePath(cfabDir: string, runId: string): string {
  return join(runDir(cfabDir, runId), 'e2e.md')
}

// The one lookup that leads outside the store: `cfab project path <id>`.

export type CliPathRunner = (projectId: string, cfabDir?: string) => Promise<ProjectPathResolution>

/** Only so that a hung `cfab` cannot leave the renderer's request pending for ever. */
const CLI_PATH_TIMEOUT_MS = 10_000

/** A read, so it bypasses CliInvoker's mutation queue. Any failure resolves to not-found; it never rejects. */
export const defaultCliPathRunner: CliPathRunner = async (projectId, cfabDir) => {
  const notFound: ProjectPathResolution = {
    project_id: projectId,
    path: null,
    branch: '',
    exists: false,
    source: 'unresolved'
  }

  const raw = await spawnCfab(['project', 'path', projectId], {
    cfabDir,
    timeoutMs: CLI_PATH_TIMEOUT_MS
  })

  try {
    const envelope = JSON.parse(raw.stdout) as {
      ok?: boolean
      data?: Partial<ProjectPathResolution>
    }
    if (!envelope.ok || !envelope.data) return notFound
    // An older cfab echoes a stored folder name back; only an absolute path names a directory.
    const path = typeof envelope.data.path === 'string' && isAbsolute(envelope.data.path) ? envelope.data.path : null
    return {
      project_id: envelope.data.project_id ?? projectId,
      path,
      branch: envelope.data.branch ?? '',
      exists: path !== null && (envelope.data.exists ?? false),
      folder: envelope.data.folder,
      source: envelope.data.source ?? (path === null ? 'unresolved' : undefined)
    }
  } catch {
    return notFound
  }
}

export async function resolveSourceRoot(
  projectId: string,
  runner: CliPathRunner = defaultCliPathRunner,
  cfabDir?: string
): Promise<ProjectPathResolution> {
  return runner(projectId, cfabDir)
}
