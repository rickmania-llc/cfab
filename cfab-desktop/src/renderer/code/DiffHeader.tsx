// DiffHeader -- the diff panel's toolbar: run chip, totals, viewed progress and the view toggles.
import { ChevronsDownUp, ChevronsUpDown, Columns2, PanelLeft, Rows2 } from 'lucide-react'
import { EntityChip } from '../components/shared'
import { openEntity } from '../workbench/openEntity'
import { cx } from '../components/shared/classNames'
import './code.css'

export type DiffViewMode = 'split' | 'unified'

export interface DiffHeaderProps {
  /** The artifact's file name, or the compared refs. */
  label: string
  runRef?: string
  range?: string
  fileCount: number
  additions: number
  deletions: number
  viewedCount: number
  viewMode: DiffViewMode
  onToggleViewMode: () => void
  treeVisible: boolean
  onToggleTree: () => void
  onCollapseAll: () => void
  onExpandAll: () => void
  degraded?: boolean
  /** The live patch hit its size cap, so later files are missing. */
  truncated?: boolean
}

export function DiffHeader({
  label,
  runRef,
  range,
  fileCount,
  additions,
  deletions,
  viewedCount,
  viewMode,
  onToggleViewMode,
  treeVisible,
  onToggleTree,
  onCollapseAll,
  onExpandAll,
  degraded,
  truncated
}: DiffHeaderProps) {
  return (
    <div className="cfab-diff-header">
      <div className="cfab-diff-header__row">
        <button
          type="button"
          className={cx('cfab-diff-header__toggle', treeVisible && 'cfab-diff-header__toggle--on')}
          onClick={onToggleTree}
          title={treeVisible ? 'Hide file tree' : 'Show file tree'}
          aria-label={treeVisible ? 'Hide file tree' : 'Show file tree'}
          aria-pressed={treeVisible}
        >
          <PanelLeft size={13} aria-hidden="true" />
        </button>
        <span className="cfab-diff-header__label" title={label}>
          {label}
        </span>
        {runRef && (
          <EntityChip target={{ entityType: 'run', ref: { run: runRef } }} label={runRef} onOpenEntity={openEntity} />
        )}
        {range && (
          <span className="cfab-diff-header__range" title={range}>
            {range}
          </span>
        )}
        {degraded && (
          <span className="cfab-diff-header__degraded" title="The artifact had no diff fence, so it was read as a raw patch">
            raw patch
          </span>
        )}
        {truncated && (
          <span className="cfab-diff-header__degraded" title="The diff was larger than the size cap; later files are missing">
            truncated
          </span>
        )}
        <div className="cfab-diff-header__spacer" />
        <span className="cfab-diff-header__stats">
          {fileCount} {fileCount === 1 ? 'file' : 'files'}{' '}
          <span className="cfab-diff-header__added">+{additions}</span>{' '}
          <span className="cfab-diff-header__removed">−{deletions}</span>
        </span>
        <span className="cfab-diff-header__viewed">
          {viewedCount}/{fileCount} viewed
        </span>
        <button
          type="button"
          className="cfab-diff-header__toggle"
          onClick={onCollapseAll}
          title="Collapse all files"
          aria-label="Collapse all files"
        >
          <ChevronsDownUp size={13} aria-hidden="true" />
        </button>
        <button
          type="button"
          className="cfab-diff-header__toggle"
          onClick={onExpandAll}
          title="Expand all files"
          aria-label="Expand all files"
        >
          <ChevronsUpDown size={13} aria-hidden="true" />
        </button>
        <button
          type="button"
          className="cfab-diff-header__toggle"
          onClick={onToggleViewMode}
          title={viewMode === 'split' ? 'Show inline' : 'Show side by side'}
          aria-label={viewMode === 'split' ? 'Show inline' : 'Show side by side'}
        >
          {viewMode === 'split' ? <Rows2 size={13} aria-hidden="true" /> : <Columns2 size={13} aria-hidden="true" />}
        </button>
      </div>
    </div>
  )
}
