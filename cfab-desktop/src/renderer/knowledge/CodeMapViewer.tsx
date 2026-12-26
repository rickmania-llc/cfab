// CodeMapViewer PORT (RD d10-knowledge-panels R3; PORT of `CodeMapTab` +
// `CodeMapTree` + `MarkdownViewer`). The split layout: `CodeMapTree` (left,
// ~280px, under the web's "Code Map" sidebar header) + the selected node's
// markdown (right), `selectedPath` defaulting to `'code-map'`. A plain,
// reusable presentational component -- embedded directly inside
// `ProjectOverview`'s Code Map tab (R2) AND wrapped by
// `panels/CodeMapViewerPanel.tsx` for the standalone `code-map-viewer`
// center tab (R1's "Open Code Map"); "Also reachable embedded" (RD R3).
//
// Selection is optionally CONTROLLED (`selectedPath`/`onSelectPath`): the
// standalone panel host writes it through Dockview params so a
// `code-map-node` EntityRef can re-point an already-open viewer
// (`openDocument`'s `navigate` merge) and the selection restores across
// reloads; the embedded ProjectOverview usage stays uncontrolled.
//
// "Open source" (C5 root resolution) -- un-stubbed by R-B1
// (d16-desktop-punch-list): every code-map node's `path` is a SOURCE
// DIRECTORY (main-side `buildCodeMapNode` recurses directories only, never
// individual files), so "open the referenced source" pre-scopes the D:13
// `code-navigator` to this project's resolved root (`openProjectSourceRoot`,
// `workbench/openEntity.ts`) rather than guessing a single file to open in
// the code viewer -- the navigator's own FileTree is where a real file
// gets opened next.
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
