// DiffFileTree -- the diff panel's left navigator: folders, per-file +/- counts and viewed marks; a click jumps to the file.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Check, ChevronDown, ChevronRight, FileDiff, FileMinus, FilePlus, FileSymlink, Folder, FolderOpen } from 'lucide-react'
import { SearchField } from '../components/shared'
import { cx } from '../components/shared/classNames'
import type { PatchFile, TreeNode } from './patch'
import './code.css'

export interface DiffFileTreeProps {
  nodes: readonly TreeNode[]
  filter: string
  onFilterChange: (value: string) => void
  activePath: string | null
  viewed: ReadonlySet<string>
  onSelect: (path: string) => void
}

const INDENT_PX = 12

function FileIcon({ file }: { file: PatchFile }) {
  if (file.status === 'added') return <FilePlus size={13} className="cfab-diff-tree__icon--added" aria-hidden="true" />
  if (file.status === 'deleted') return <FileMinus size={13} className="cfab-diff-tree__icon--deleted" aria-hidden="true" />
  if (file.status === 'renamed') return <FileSymlink size={13} aria-hidden="true" />
  return <FileDiff size={13} aria-hidden="true" />
}

export function DiffFileTree({ nodes, filter, onFilterChange, activePath, viewed, onSelect }: DiffFileTreeProps) {
  const [closedDirs, setClosedDirs] = useState<ReadonlySet<string>>(() => new Set())
  const activeRowRef = useRef<HTMLButtonElement | null>(null)
  const filtering = filter.trim().length > 0

  useEffect(() => {
    activeRowRef.current?.scrollIntoView({ block: 'nearest' })
  }, [activePath])

  function toggleDir(path: string): void {
    setClosedDirs((prev) => {
      const next = new Set(prev)
      if (next.has(path)) next.delete(path)
      else next.add(path)
      return next
    })
  }

  function renderNodes(list: readonly TreeNode[], depth: number): ReactNode {
    return list.map((node) => {
      const indent = { paddingLeft: 6 + depth * INDENT_PX }
      if (node.kind === 'dir') {
        // A filter shows every match, so it opens every folder on the way to one.
        const open = filtering || !closedDirs.has(node.path)
        return (
          <div key={`d:${node.path}`}>
            <button type="button" className="cfab-diff-tree__row" style={indent} onClick={() => toggleDir(node.path)}>
              {open ? <ChevronDown size={12} aria-hidden="true" /> : <ChevronRight size={12} aria-hidden="true" />}
              {open ? <FolderOpen size={13} aria-hidden="true" /> : <Folder size={13} aria-hidden="true" />}
              <span className="cfab-diff-tree__name">{node.name}</span>
            </button>
            {open && renderNodes(node.children, depth + 1)}
          </div>
        )
      }
      const { file } = node
      const active = file.path === activePath
      return (
        <button
          key={`f:${file.path}`}
          ref={active ? activeRowRef : undefined}
          type="button"
          className={cx(
            'cfab-diff-tree__row',
            'cfab-diff-tree__row--file',
            active && 'cfab-diff-tree__row--active',
            viewed.has(file.path) && 'cfab-diff-tree__row--viewed'
          )}
          style={{ paddingLeft: 6 + depth * INDENT_PX + 12 }}
          title={file.path}
          onClick={() => onSelect(file.path)}
        >
          <FileIcon file={file} />
          <span className="cfab-diff-tree__name">{node.name}</span>
          <span className="cfab-diff-tree__counts">
            <span className="cfab-diff-header__added">+{file.additions}</span>
            <span className="cfab-diff-header__removed">−{file.deletions}</span>
          </span>
          <span className="cfab-diff-tree__viewed" aria-label={viewed.has(file.path) ? 'Viewed' : undefined}>
            {viewed.has(file.path) && <Check size={12} aria-hidden="true" />}
          </span>
        </button>
      )
    })
  }

  return (
    <nav className="cfab-diff-tree" aria-label="Changed files">
      <div className="cfab-diff-tree__search">
        <SearchField value={filter} onChange={onFilterChange} placeholder="Filter files…" ariaLabel="Filter changed files" />
      </div>
      <div className="cfab-diff-tree__list">
        {nodes.length === 0 ? <p className="cfab-diff-tree__empty">No files match</p> : renderNodes(nodes, 0)}
      </div>
    </nav>
  )
}
