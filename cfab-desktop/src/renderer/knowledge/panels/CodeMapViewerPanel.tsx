// The selection lives in the Dockview params, so a `code-map-node` ref re-points an open viewer and restore keeps it.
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
