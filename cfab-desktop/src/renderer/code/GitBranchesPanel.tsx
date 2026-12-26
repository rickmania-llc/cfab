// The `git-branches` tab: a project's local branches with their last commit, ahead/behind against a chosen base,
// and, for branches a factory run made, that run and how far the branch has moved since it was tested. The base
// lives in the panel's params, so it survives section switches and restarts.
import { useMemo, useState } from 'react'
import type { IDockviewPanelProps } from 'dockview-react'
import { Eye, FolderGit2, GitBranch, GitCompareArrows } from 'lucide-react'
import type { FactoryRunSummary } from '../../shared/types/factory'
import type { GitBranchInfo } from '../../shared/types/git'
import { isPaused } from '../../shared/runStatus'
import { EmptyState, MarkdownSkeleton, SearchField } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { useFactoryRuns } from '../factory/useFactory'
import { openEntity } from '../workbench/openEntity'
import { switchUniverse } from '../workbench/universeStore'
import { useWorkbenchStore } from '../workbench/workbenchStore'
import { useGitViewStore, type GitViewMode } from './gitViewStore'
import { runLabel, tagsByBranch, type BranchRunTag } from './factoryBranchTags'
import { DriftNote } from './GitDriftNote'
import { useGitQuery, useGitRepo } from './hooks/useGit'
import { relativeTime } from './relativeTime'
import '../factory/factory.css'
import './code.css'

export interface GitBranchesPanelParams {
  root: string
  projectId: string
  /** The branch ahead/behind is measured against; omitted means the checked-out branch. */
  base?: string
}

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? '' : 's'}`
}

function runDotStatus(run: FactoryRunSummary): string {
  return isPaused(run) ? 'paused' : run.status
}

function RunChip({ tag }: { tag: BranchRunTag }) {
  const { latest, runs } = tag
  const title = runs.map((run) => `${runLabel(run.run_id)}  ${runDotStatus(run)}  ${run.started_at}`).join('\n')
  return (
    <button
      type="button"
      className="cfab-git-branches__run-chip"
      title={`Factory runs on this branch, newest first:\n${title}`}
      onClick={() => openEntity({ entityType: 'run', ref: { run: latest.run_id } })}
    >
      <span className={`cfab-run-row__dot cfab-run-row__dot--${runDotStatus(latest)}`} aria-hidden="true" />
      <span>{runLabel(latest.run_id)}</span>
      {runs.length > 1 && <span className="cfab-git-branches__run-more">+{runs.length - 1}</span>}
    </button>
  )
}

interface BranchRowProps {
  branch: GitBranchInfo
  base: string | undefined
  /** What Compare diffs this branch against; Compare is off when it is the branch itself. */
  compareBase: string | undefined
  tag: BranchRunTag | undefined
  root: string
  projectId: string
  onShow: (mode: GitViewMode) => void
}

function BranchRow({ branch, base, compareBase, tag, root, projectId, onShow }: BranchRowProps) {
  const canCompare = Boolean(compareBase && compareBase !== branch.name)
  const isBase = branch.name === base
  const hasCounts = branch.ahead !== undefined && branch.behind !== undefined
  return (
    <div className={cx('cfab-git-branches__row', branch.isHead && 'cfab-git-branches__row--head')}>
      <div className="cfab-git-branches__line">
        <GitBranch size={13} aria-hidden="true" className="cfab-git-branches__icon" />
        <span className="cfab-git-branches__name" title={branch.name}>
          {branch.name}
        </span>
        {branch.isHead && <span className="cfab-git-branches__pill">checked out</span>}
        {!branch.isHead && branch.worktreePath && (
          <span className="cfab-git-branches__pill" title={`Checked out in ${branch.worktreePath}`}>
            <FolderGit2 size={11} aria-hidden="true" /> worktree
          </span>
        )}
        {isBase ? (
          <span className="cfab-git-branches__pill cfab-git-branches__pill--base">base</span>
        ) : (
          hasCounts && (
            <span
              className="cfab-git-branches__counts"
              title={`${plural(branch.ahead ?? 0, 'commit')} ahead of ${base}, ${branch.behind} behind`}
            >
              ↑{branch.ahead} ↓{branch.behind}
            </span>
          )
        )}
        {tag && <RunChip tag={tag} />}
        <div className={cx('cfab-git-branches__actions', !tag && 'cfab-git-branches__actions--push')}>
          <button
            type="button"
            title={`Browse the files as of ${branch.name}, read-only`}
            onClick={() => onShow({ kind: 'browse', ref: branch.name })}
          >
            <Eye size={12} aria-hidden="true" /> Browse
          </button>
          <button
            type="button"
            disabled={!canCompare}
            title={canCompare ? `What ${branch.name} changed since it forked from ${compareBase}` : 'Nothing to compare it with'}
            onClick={() => compareBase && onShow({ kind: 'compare', base: compareBase, head: branch.name })}
          >
            <GitCompareArrows size={12} aria-hidden="true" /> Compare
          </button>
        </div>
      </div>
      <div className="cfab-git-branches__meta">
        <span className="cfab-git-branches__subject" title={branch.subject}>
          {branch.subject}
        </span>
        <span className="cfab-git-branches__byline">
          {branch.author} · {relativeTime(branch.committedAt)}
        </span>
      </div>
      {tag && <DriftNote root={root} projectId={projectId} branch={branch.name} tested={tag.tested} />}
    </div>
  )
}

export function GitBranchesPanel({ api, params }: IDockviewPanelProps<GitBranchesPanelParams>) {
  const { root, projectId, base } = params
  const [filter, setFilter] = useState('')
  const repo = useGitRepo(projectId, root)
  const isRepo = repo.data?.kind === 'repo'
  const toplevel = repo.data?.kind === 'repo' ? repo.data.toplevel : undefined
  const list = useGitQuery(['git', projectId, 'branches', root, base ?? ''], () => window.cfab.git.listBranches(root, base), isRepo)
  const { data: runsData } = useFactoryRuns()
  const openGitView = useGitViewStore((state) => state.openGitView)
  const dockApi = useWorkbenchStore((state) => state.dockviewApi)
  const tags = useMemo(
    () => tagsByBranch(runsData?.runs ?? [], { projectId, root, toplevel }),
    [runsData, projectId, root, toplevel]
  )

  if (repo.data && !isRepo) return <EmptyState icon={GitBranch} message="Not a git repository" hint={root} />
  if (!list.data) return <MarkdownSkeleton />
  if (!list.data.ok) return <EmptyState icon={GitBranch} message="Could not list branches" hint={list.data.error} />

  const branches = list.data.branches
  const effectiveBase = list.data.base
  const needle = filter.toLowerCase()
  const visible = needle
    ? branches.filter((branch) => branch.name.toLowerCase().includes(needle) || branch.subject.toLowerCase().includes(needle))
    : branches
  const tagged = branches.filter((branch) => tags.has(branch.name)).length
  const baseOptions = effectiveBase && !branches.some((branch) => branch.name === effectiveBase) ? [effectiveBase] : []
  const localNames = new Set(branches.map((branch) => branch.name))

  // A factory branch compares against the branch its run was cut from, when that still exists locally.
  function compareBaseFor(branch: GitBranchInfo): string | undefined {
    const recorded = tags.get(branch.name)?.latest.base_branch
    return recorded && localNames.has(recorded) ? recorded : effectiveBase
  }

  function show(mode: GitViewMode): void {
    openGitView(projectId, mode)
    if (dockApi) switchUniverse(dockApi, 'code')
  }

  return (
    <div className="cfab-git-branches">
      <div className="cfab-git-branches__header">
        <div className="cfab-git-branches__summary">
          {branches.length} local {branches.length === 1 ? 'branch' : 'branches'}
          {tagged > 0 && ` · ${tagged} from factory runs`}
          {list.data.truncated && ' · showing the most recent'}
        </div>
        <label className="cfab-git-branches__base">
          <span>Compare against</span>
          <select value={effectiveBase ?? ''} onChange={(event) => api.updateParameters({ base: event.target.value })}>
            {[...baseOptions, ...branches.map((branch) => branch.name)].map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <SearchField value={filter} onChange={setFilter} placeholder="Filter branches…" ariaLabel="Filter branches" />
      </div>
      {branches.length === 0 ? (
        <EmptyState icon={GitBranch} message="No branches yet" hint="The repository has no commits." />
      ) : visible.length === 0 ? (
        <EmptyState icon={GitBranch} message="No matches" hint={`No branches match "${filter}"`} />
      ) : (
        <div className="cfab-git-branches__list">
          {visible.map((branch) => (
            <BranchRow
              key={branch.name}
              branch={branch}
              base={effectiveBase}
              compareBase={compareBaseFor(branch)}
              tag={tags.get(branch.name)}
              root={root}
              projectId={projectId}
              onShow={show}
            />
          ))}
        </div>
      )}
    </div>
  )
}

export default GitBranchesPanel
