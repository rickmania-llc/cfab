// Which local branches the factory made. Branch names are user-confirmed, not a pattern, so a branch is tagged only
// when a run of this project recorded it as its dev branch. Several runs can share one branch (the factory resets
// it with `worktree add -B`), so every run is kept, newest first.
import type { FactoryRunSummary } from '../../shared/types/factory'

export interface BranchRunTag {
  latest: FactoryRunSummary
  runs: FactoryRunSummary[]
  /** The newest run that recorded a tested commit, for the drift note. */
  tested?: FactoryRunSummary
}

function trimSlash(path: string): string {
  return path.replace(/\/+$/, '')
}

// A recorded root can go stale when a project moves, so the project id still claims the run.
function belongsToProject(run: FactoryRunSummary, projectId: string, roots: readonly string[]): boolean {
  if (run.project_root && roots.includes(trimSlash(run.project_root))) return true
  return run.project_name === projectId
}

export function tagsByBranch(
  runs: readonly FactoryRunSummary[],
  project: { projectId: string; root: string; toplevel?: string }
): Map<string, BranchRunTag> {
  const roots = [project.root, project.toplevel].filter((root): root is string => Boolean(root)).map(trimSlash)
  const byBranch = new Map<string, FactoryRunSummary[]>()
  for (const run of runs) {
    if (!run.dev_branch || !belongsToProject(run, project.projectId, roots)) continue
    const list = byBranch.get(run.dev_branch) ?? []
    list.push(run)
    byBranch.set(run.dev_branch, list)
  }
  const tags = new Map<string, BranchRunTag>()
  for (const [branch, list] of byBranch) {
    list.sort((a, b) => b.started_at.localeCompare(a.started_at))
    tags.set(branch, { latest: list[0], runs: list, tested: list.find((run) => run.deploy_commit) })
  }
  return tags
}

// Factory run ids are UUIDs; shorter, already-prefixed ids are shown whole.
export function runLabel(runId: string): string {
  return runId.startsWith('run-') ? runId : `run ${runId.slice(0, 8)}`
}
