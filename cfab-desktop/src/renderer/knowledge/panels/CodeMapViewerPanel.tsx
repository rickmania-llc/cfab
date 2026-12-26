// CodeMapViewerPanel (RD d10-knowledge-panels R7) -- the Dockview panel-host
// wrapper registered at `code-map-viewer`. `params.projectId` is identity-
// only; `params.selectedPath` is the panel-local selection, and the Dockview
// params ARE its single source of truth (stateless write-through via
// `api.updateParameters`, the planning-panel convention) -- so a
// `code-map-node` EntityRef re-points an already-open viewer via
// `openDocument`'s `navigate` merge, and the selection restores on
// reopen/perspective-restore.
import type { IDockviewPanelProps } from 'dockview-react'
import type { CodeMapViewerPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { CodeMapViewer } from '../CodeMapViewer'

export function CodeMapViewerPanel({ api, params }: IDockviewPanelProps<CodeMapViewerPanelParams>) {
  return (
    <CodeMapViewer
      projectId={params.projectId}
      selectedPath={params.selectedPath ?? 'code-map'}
      onSelectPath={(selectedPath) => api.updateParameters({ selectedPath })}
      onOpenEntity={openEntity}
    />
  )
}

export default CodeMapViewerPanel
