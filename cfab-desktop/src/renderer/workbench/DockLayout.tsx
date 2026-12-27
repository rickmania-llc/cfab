// The dockview surface: the left navigator dock and the center documents. The chrome around it is plain React in
// `App.tsx`. One-time wiring on the dockview api goes through `runOncePerInstance` (`strictModeGuard.ts`).
import { useRef } from 'react'
import { DockviewReact, type DockviewApi, type DockviewReadyEvent } from 'dockview-react'
import 'dockview-react/dist/styles/dockview.css'
import './dockviewTheme.css'
import { cfabDockviewTheme } from './dockviewTheme'
import { runOncePerInstance } from './strictModeGuard'
import { PANEL_REGISTRY } from './panelRegistry'
import { createLeftNavigatorDock, hideLeftDockTabHeader } from './edgeDocks'
import { EmptyWatermark } from './EmptyWatermark'
import { CenterTabActions } from './CenterTabActions'
import { loadInitialLayout, useLayoutAutoSave } from './layoutPersistence'
import { beginRestore, endRestore } from './saveSuppression'
import { STANDARD_WORKBENCH_STATE } from './standardLayout'
import { useWorkbenchStore } from './workbenchStore'

export function DockLayout() {
  const apiRef = useRef<DockviewApi | null>(null)
  const containerRef = useRef<HTMLDivElement>(null)

  function handleReady(event: DockviewReadyEvent): void {
    runOncePerInstance(apiRef, event.api, (api) => {
      createLeftNavigatorDock(api)
      hideLeftDockTabHeader(api)
      // The standard state applies when nothing usable is saved. Auto-save is held off until the load ends: the
      // left group's first dimension event fires during the await and would save empty stores over the user's.
      beginRestore()
      void loadInitialLayout(api, STANDARD_WORKBENCH_STATE, () => apiRef.current === api).finally(
        endRestore
      )
      // For the chrome outside this component (rails, status bar).
      useWorkbenchStore.getState().setDockviewApi(api)
    })
  }

  useLayoutAutoSave(apiRef)

  return (
    <DockviewReact
      ref={containerRef}
      components={PANEL_REGISTRY}
      theme={cfabDockviewTheme}
      watermarkComponent={EmptyWatermark}
      rightHeaderActionsComponent={CenterTabActions}
      onReady={handleReady}
      // The structure is fixed: no dragging tabs into new splits or groups, no floating groups or popouts.
      disableDnd={true}
      disableFloatingGroups={true}
    />
  )
}

export default DockLayout
