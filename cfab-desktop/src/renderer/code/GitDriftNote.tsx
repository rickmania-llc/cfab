// How far a factory branch has moved since its run was tested, from the run's recorded deploy commit.
import type { FactoryRunSummary } from '../../shared/types/factory'
import { runLabel } from './factoryBranchTags'
import { useGitQuery } from './hooks/useGit'
import './code.css'

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? '' : 's'}`
}

export function DriftNote({ root, projectId, branch, tested }: { root: string; projectId: string; branch: string; tested?: FactoryRunSummary }) {
  const commit = tested?.deploy_commit
  const { data } = useGitQuery(
    ['git', projectId, 'drift', root, commit ?? '', branch],
    () => window.cfab.git.drift(root, commit ?? '', branch),
    Boolean(commit)
  )
  if (!tested || !data) return null
  const run = runLabel(tested.run_id)
  if (data.status === 'unknown-commit') {
    return <span className="cfab-git-branches__drift cfab-git-branches__drift--warn">Tested commit of {run} not found</span>
  }
  if (data.status !== 'ok') return null
  if (!data.ancestor) {
    return <span className="cfab-git-branches__drift cfab-git-branches__drift--warn">Branch rewritten since {run} was tested</span>
  }
  if (data.count === 0) return <span className="cfab-git-branches__drift">Unchanged since {run} was tested</span>
  return (
    <span className="cfab-git-branches__drift cfab-git-branches__drift--moved">
      {plural(data.count, 'commit')} since {run} was tested
    </span>
  )
}
