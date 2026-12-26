// The navigator's banner while it shows another branch: what is being browsed or compared, the base it is compared
// against, how far a factory branch moved since testing, and the way back to the working tree.
import { useMemo } from 'react'
import { Eye, GitCompareArrows, ListChecks, X } from 'lucide-react'
import type { GitChangeList } from '../../shared/types/git'
import { useFactoryRuns } from '../factory/useFactory'
import { shortRef } from './codeDocuments'
import { tagsByBranch } from './factoryBranchTags'
import { DriftNote } from './GitDriftNote'
import type { GitViewMode } from './gitViewStore'
import { useGitQuery } from './hooks/useGit'
import './code.css'

export interface GitModeBannerProps {
  mode: Exclude<GitViewMode, { kind: 'worktree' }>
  projectId: string
  root: string
  toplevel: string | undefined
  changes: GitChangeList | undefined
  onChangeBase: (base: string) => void
  onReviewAll: () => void
  onExit: () => void
}

export function GitModeBanner({ mode, projectId, root, toplevel, changes, onChangeBase, onReviewAll, onExit }: GitModeBannerProps) {
  const isCompare = mode.kind === 'compare'
  const branches = useGitQuery(['git', projectId, 'branches', root, ''], () => window.cfab.git.listBranches(root), isCompare)
  const { data: runsData } = useFactoryRuns()
  const tag = useMemo(
    () => (isCompare ? tagsByBranch(runsData?.runs ?? [], { projectId, root, toplevel }).get(mode.head) : undefined),
    [isCompare, runsData, projectId, root, toplevel, mode]
  )

  const exit = (
    <button type="button" className="cfab-git-mode__exit" title="Back to the working tree" aria-label="Back to the working tree" onClick={onExit}>
      <X size={13} />
    </button>
  )

  if (mode.kind === 'browse') {
    return (
      <div className="cfab-git-mode">
        <div className="cfab-git-mode__line">
          <Eye size={13} aria-hidden="true" />
          <span className="cfab-git-mode__title">
            Browsing <span className="cfab-git-mode__ref">{shortRef(mode.ref)}</span>
          </span>
          <span className="cfab-git-mode__hint">read-only</span>
          {exit}
        </div>
      </div>
    )
  }

  const names = branches.data?.branches.map((branch) => branch.name) ?? []
  const baseOptions = names.includes(mode.base) ? names : [mode.base, ...names]
  const missing = changes && !changes.ok && changes.error === 'unknown-ref'
  return (
    <div className="cfab-git-mode">
      <div className="cfab-git-mode__line">
        <GitCompareArrows size={13} aria-hidden="true" />
        <span className="cfab-git-mode__title" title={`What ${mode.head} changed since it forked from ${mode.base}`}>
          <span className="cfab-git-mode__ref">{shortRef(mode.head)}</span>
        </span>
        {exit}
      </div>
      {missing ? (
        <div className="cfab-git-mode__line cfab-git-mode__line--warn">
          {shortRef(mode.head)} or {shortRef(mode.base)} no longer exists
        </div>
      ) : (
        <>
          <div className="cfab-git-mode__line">
            <label className="cfab-git-mode__base">
              <span>since forking from</span>
              <select value={mode.base} onChange={(event) => onChangeBase(event.target.value)}>
                {baseOptions
                  .filter((name) => name !== mode.head)
                  .map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
              </select>
            </label>
          </div>
          <div className="cfab-git-mode__line">
            <span className="cfab-git-mode__hint">
              {changes?.ok
                ? `${changes.changes.length} file${changes.changes.length === 1 ? '' : 's'}${changes.truncated ? '+' : ''}${
                    changes.mergeBase ? ` · merge-base ${changes.mergeBase.slice(0, 7)}` : ' · no common history'
                  }`
                : 'Comparing…'}
            </span>
            <button
              type="button"
              className="cfab-git-mode__review"
              disabled={!changes?.ok || changes.changes.length === 0}
              onClick={onReviewAll}
              title="Review every changed file in one stacked diff"
            >
              <ListChecks size={12} aria-hidden="true" /> Review all
            </button>
          </div>
          {tag?.tested && <DriftNote root={root} projectId={projectId} branch={mode.head} tested={tag.tested} />}
        </>
      )}
    </div>
  )
}

export default GitModeBanner
