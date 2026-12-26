export const NOT_INDEXED_PROJECT_HINT =
  "Run /cfab-index in a Claude Code session started in the project's repository."
export const NO_PROJECTS_BOARD_HINT =
  "Run /cfab-index in a Claude Code session started in a project's repository to see it here."
export const PROJECT_DOCUMENT_HINT =
  "The initial index writes it: run /cfab-index in a Claude Code session started in the project's repository."
export const NOT_INDEXED_SENTENCE =
  'Not indexed yet. The initial index maps the project: run /cfab-index in a Claude Code session started in its repository, or start it from here.'

const NOT_INDEXED_STATUSES = new Set(['pending', 'in_progress', 'failed'])

export type ProjectStatusTone = 'success' | 'active' | 'neutral' | 'error'

export interface ProjectStatusDisplay {
  label: string
  tone: ProjectStatusTone
  tooltip?: string
}

export interface IndexLaunchArgs {
  agentType: 'knowledge'
  attachment: { type: 'project'; ref: string }
  intent: { kind: 'workflow'; workflow: 'knowledge'; taskSuffix: string }
  cwd?: string
}

/** A registered project whose initial index is not complete. */
export function isNotIndexed(status: string | null | undefined): boolean {
  return typeof status === 'string' && NOT_INDEXED_STATUSES.has(status)
}

export function projectStatusDisplay(status: string): ProjectStatusDisplay {
  switch (status) {
    case 'complete':
      return { label: 'complete', tone: 'success' }
    case 'pending':
      return { label: 'not indexed', tone: 'neutral', tooltip: 'Not indexed yet: /cfab-index runs the initial index.' }
    case 'in_progress':
      return {
        label: 'index in progress',
        tone: 'active',
        tooltip: 'An initial index was started and is not finished; /cfab-index continues it.'
      }
    case 'failed':
      return { label: 'index failed', tone: 'error', tooltip: 'The run was given up; /cfab-index takes it up again.' }
    default:
      return { label: status, tone: 'neutral' }
  }
}

/** Whether an update action is shown: a stale or busy indexed project, never one that is not indexed. */
export function offersUpdate(status: string, stalenessStatus: string | null | undefined, busy: boolean): boolean {
  if (isNotIndexed(status)) return false
  return stalenessStatus === 'stale' || busy
}

/** The Index action's launch; the one launch that starts in the project's directory, so the run reads without prompts. */
export function indexLaunchArgs(projectId: string, resolvedPath: string | null, pathExists: boolean): IndexLaunchArgs {
  const args: IndexLaunchArgs = {
    agentType: 'knowledge',
    attachment: { type: 'project', ref: projectId },
    intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: ` index init project: ${projectId}` }
  }
  if (resolvedPath && pathExists) args.cwd = resolvedPath
  return args
}
