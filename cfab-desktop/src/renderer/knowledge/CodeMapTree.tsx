// The code-map tree, open two levels deep. A directory with no `index.md` can be expanded but not selected.
import { useState } from 'react'
import { ChevronDown, ChevronRight, FileText, Folder, FolderOpen } from 'lucide-react'
import type { CodeMapNode } from '../../shared/types/knowledge'
import { cx } from '../components/shared/classNames'
import './codeMapViewer.css'

export interface CodeMapTreeProps {
  node: CodeMapNode
  selectedPath: string
  onSelect: (path: string) => void
  depth?: number
}

export function CodeMapTree({ node, selectedPath, onSelect, depth = 0 }: CodeMapTreeProps) {
  const [expanded, setExpanded] = useState(depth < 2)
  const isSelected = node.path === selectedPath
  const hasChildren = node.children.length > 0

  function handleClick(): void {
    if (hasChildren) setExpanded((value) => !value)
    if (node.has_content) onSelect(node.path)
  }

  return (
    <div className="cfab-code-map-tree__node">
      <button
        type="button"
        className={cx('cfab-code-map-tree__row', isSelected && 'cfab-code-map-tree__row--selected')}
        style={{ paddingLeft: 8 + depth * 14 }}
        onClick={handleClick}
        disabled={!node.has_content && !hasChildren}
      >
        {hasChildren ? (
          expanded ? (
            <ChevronDown size={12} className="cfab-code-map-tree__chevron" />
          ) : (
            <ChevronRight size={12} className="cfab-code-map-tree__chevron" />
          )
        ) : (
          <span className="cfab-code-map-tree__chevron-spacer" />
        )}
        {hasChildren ? (
          expanded ? (
            <FolderOpen size={13} className="cfab-code-map-tree__icon--folder" aria-hidden="true" />
          ) : (
            <Folder size={13} className="cfab-code-map-tree__icon--folder" aria-hidden="true" />
          )
        ) : (
          <FileText size={13} className="cfab-code-map-tree__icon--file" aria-hidden="true" />
        )}
        <span className="cfab-code-map-tree__name">{node.name}</span>
        {hasChildren && node.has_content && <span className="cfab-code-map-tree__doc-badge">doc</span>}
      </button>
      {expanded &&
        node.children.map((child) => (
          <CodeMapTree key={child.path} node={child} selectedPath={selectedPath} onSelect={onSelect} depth={depth + 1} />
        ))}
    </div>
  )
}

export default CodeMapTree
