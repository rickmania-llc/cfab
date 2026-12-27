// The code-map tree beside the selected node's document, inside the project overview and as its own tab. The tab
// controls the selection, so a `code-map-node` ref can re-point an open viewer and the selection is restored.
import { useState } from 'react'
import { ExternalLink, FileQuestion, FolderTree } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import { EmptyState, MarkdownSkeleton, MarkdownViewer } from '../components/shared'
import { useCodeMapTree, useDocument } from './hooks/useKnowledge'
import { CodeMapTree } from './CodeMapTree'
import { openProjectSourceRoot } from '../workbench/openEntity'
import './codeMapViewer.css'

export interface CodeMapViewerProps {
  projectId: string
  /** Controlled selection (standalone panel host); omit for the embedded uncontrolled usage. */
  selectedPath?: string
  onSelectPath?: (path: string) => void
  onOpenEntity: (ref: EntityRef) => void
}

export function CodeMapViewer({ projectId, selectedPath, onSelectPath, onOpenEntity }: CodeMapViewerProps) {
  const [internalPath, setInternalPath] = useState('code-map')
  const path = selectedPath ?? internalPath
  const selectPath = onSelectPath ?? setInternalPath
  const { data: treeResponse, isLoading: treeLoading } = useCodeMapTree(projectId)
  const { data: doc, isLoading: docLoading } = useDocument(projectId, path)

  return (
    <div className="cfab-code-map-viewer">
      <div className="cfab-code-map-viewer__tree">
        <div className="cfab-code-map-viewer__tree-header">
          <FolderTree size={13} aria-hidden="true" />
          <span>Code Map</span>
        </div>
        <div className="cfab-code-map-viewer__tree-body">
          {treeLoading && !treeResponse ? (
            <MarkdownSkeleton />
          ) : treeResponse ? (
            <CodeMapTree node={treeResponse.tree} selectedPath={path} onSelect={selectPath} />
          ) : (
            <EmptyState icon={FileQuestion} message="No code map generated yet" />
          )}
        </div>
      </div>
      <div className="cfab-code-map-viewer__content">
        <div className="cfab-code-map-viewer__content-toolbar">
          <button
            type="button"
            title="Browse this project's source in the Code navigator"
            aria-label="Open source"
            onClick={() => openProjectSourceRoot(projectId)}
          >
            <ExternalLink size={13} />
            <span>Open source</span>
          </button>
        </div>
        <div className="cfab-code-map-viewer__content-body">
          {docLoading && !doc ? (
            <MarkdownSkeleton />
          ) : !doc?.exists || !doc.content ? (
            <EmptyState icon={FileQuestion} message="No content for this node" />
          ) : (
            <MarkdownViewer content={doc.content} onOpenEntity={onOpenEntity} />
          )}
        </div>
      </div>
    </div>
  )
}

export default CodeMapViewer
