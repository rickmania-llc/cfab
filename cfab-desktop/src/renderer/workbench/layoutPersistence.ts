// Saves and restores the workbench state. Main discards unreadable and old-version files; only the renderer knows
// which panel types exist, so that check is here.
import { useEffect, type RefObject } from 'react'
import type { DockviewApi, IDockviewPanel } from 'dockview-react'
import { CURRENT_SESSION_LAYOUT_NAME, type WorkbenchSessionState } from '../../shared/ipc'
import { isUsableLayout, withoutOldNames } from '../../shared/savedLayout'
import { captureKnowledgeGraphGeometry, useKnowledgeGraphStore } from '../knowledge/knowledgeGraphStore'
import { useTerminalStore } from '../terminal/terminalStore'
import { isCenterGroup } from './centerDocument'
import { hideLeftDockTabHeader } from './edgeDocks'
import { ensureBotsPage } from './botsPage'
import { showLeftDockFor } from './navigatorSwap'
import { PANEL_REGISTRY } from './panelRegistry'
import {
  cancelPendingBurstSave,
  isSaveCompositionUnsafe,
  isSavingSuppressed,
  openEchoWindow,
  runWithRestoreSuppressed,
  setSaveHandle
} from './saveSuppression'
import { useUniverseStore } from './universeStore'
import { useWorkbenchStore } from './workbenchStore'

export { CURRENT_SESSION_LAYOUT_NAME }

const SAVE_DEBOUNCE_MS = 350

/**
 * `Object.hasOwn`, not `in`: a stored name like `__proto__` or `constructor` passes `in`, then crashes dockview or
 * React later, outside every try/catch, and there is no error boundary around the dock.
 */
function isRegisteredPanelType(name: string): boolean {
  return Object.hasOwn(PANEL_REGISTRY, name)
}

/** Throws if the state cannot be applied; callers then fall back. Saving is suppressed meanwhile. */
export function applyWorkbenchState(api: DockviewApi, state: WorkbenchSessionState): void {
  runWithRestoreSuppressed(() => {
    // The universes are seeded first, so no panel mounts against the wrong universe's records.
    useUniverseStore.getState().seedUniverses(state.universes, state.activeUniverse)
    const workbench = useWorkbenchStore.getState()
    workbench.setActivityExpanded(state.rightRail.activityExpanded)
    workbench.setActivityWidth(state.rightRail.activityWidth)
    useTerminalStore.getState().setDrawerHeight(state.drawer.height)
    // The graph panel reads its store as it mounts inside `fromJSON`, so seed it first.
    useKnowledgeGraphStore.getState().seed(state.knowledgeGraph)
    api.fromJSON(state.dock)
    // `fromJSON` loses the hidden tab header of an edge group.
    hideLeftDockTabHeader(api)
    showLeftDockFor(api, state.activeUniverse)
    // `fromJSON` detaches the active tab's content when an always-rendered tab is restored after it; opening the
    // tab again attaches it.
    for (const group of api.groups.filter(isCenterGroup)) {
      if (group.activePanel) group.model.openPanel(group.activePanel, { skipSetGroupActive: true })
    }
    if (state.activeUniverse === 'agents') ensureBotsPage(api)
  })
}

/**
 * Restores the saved state, or `fallbackState` on any failure; never throws. `isCurrent` stops the chain of a
 * disposed api (StrictMode mounts twice), which would otherwise still write the shared stores.
 */
export async function loadInitialLayout(
  api: DockviewApi,
  fallbackState: WorkbenchSessionState,
  isCurrent: () => boolean = () => true
): Promise<void> {
  try {
    const loaded = withoutOldNames(await window.cfab.layout.load(CURRENT_SESSION_LAYOUT_NAME))
    if (!isCurrent()) return
    if (!isUsableLayout(loaded, isRegisteredPanelType)) {
      throw new Error('stored session state failed the v3 structural / registry compatibility gate')
    }
    applyWorkbenchState(api, loaded)
    return
  } catch (err) {
    console.warn('[layout] falling back to the shipped default workbench state:', err)
  }
  if (!isCurrent()) return
  try {
    applyWorkbenchState(api, fallbackState)
  } catch (fallbackErr) {
    console.error('[layout] shipped fallback workbench state failed to apply:', fallbackErr)
  }
}

/** The active universe is captured from the dock first. Do not call while a switch or restore is in progress. */
export function composeWorkbenchState(api: DockviewApi): WorkbenchSessionState {
  useUniverseStore.getState().captureActiveUniverse(api)
  const { universes, activeUniverse } = useUniverseStore.getState()
  const { activityExpanded, activityWidth } = useWorkbenchStore.getState()
  const { drawerHeight } = useTerminalStore.getState()
  return {
    dock: api.toJSON(),
    universes,
    activeUniverse,
    rightRail: { activityExpanded, activityWidth },
    drawer: { height: drawerHeight },
    knowledgeGraph: captureKnowledgeGraphGeometry()
  }
}

/** Saves on user layout changes, and on chrome and graph state changes, which fire no dockview event. */
export function useLayoutAutoSave(apiRef: RefObject<DockviewApi | null>): void {
  useEffect(() => {
    const api = apiRef.current
    if (!api) return

    let debounceTimer: ReturnType<typeof setTimeout> | undefined
    let suppressNextMutation = false

    const saveNow = (): void => {
      clearTimeout(debounceTimer)
      // A save during a universe switch or restore would capture a half-built tab set.
      if (isSaveCompositionUnsafe()) return
      // Not retried: the next change saves a full snapshot again.
      void window.cfab.layout
        .save(CURRENT_SESSION_LAYOUT_NAME, composeWorkbenchState(api))
        .catch((err: unknown) => console.warn('[layout] session save failed:', err))
    }

    const scheduleSave = (): void => {
      clearTimeout(debounceTimer)
      debounceTimer = setTimeout(saveNow, SAVE_DEBOUNCE_MS)
    }

    const saveUnlessEcho = (): void => {
      if (isSavingSuppressed()) return
      scheduleSave()
    }

    // Republished on every mount, so a StrictMode remount saves through the live api.
    setSaveHandle({ saveNow })

    // Resizing or collapsing the left dock fires neither `onDidMutateLayout` nor `onDidLayoutChange`, as edge groups
    // sit outside the grid. So watch the group itself, again after each `fromJSON`.
    let edgeDisposables: Array<{ dispose(): void }> = []
    const wireLeftGroup = (): void => {
      for (const d of edgeDisposables) d.dispose()
      edgeDisposables = []
      const group = api.getEdgeGroup('left')
      if (!group) return
      edgeDisposables.push(group.onDidCollapsedChange(saveUnlessEcho))
      edgeDisposables.push(group.onDidDimensionsChange(saveUnlessEcho))
    }

    // `updateParameters` (a panel's tab or selection) fires only the panel's own event.
    const paramDisposables = new Map<string, { dispose(): void }>()
    const wireParams = (panel: IDockviewPanel): void => {
      paramDisposables.get(panel.id)?.dispose()
      paramDisposables.set(panel.id, panel.api.onDidParametersChange(saveUnlessEcho))
    }
    const wireAllParams = (): void => {
      for (const panel of api.panels) wireParams(panel)
    }
    const disposeAddPanel = api.onDidAddPanel(wireParams)
    const disposeRemovePanel = api.onDidRemovePanel((panel) => {
      paramDisposables.get(panel.id)?.dispose()
      paramDisposables.delete(panel.id)
    })

    const disposeFromJSON = api.onDidLayoutFromJSON(() => {
      suppressNextMutation = true
      // A restore emits a burst of events that may start before this one, so cancel a scheduled save as well.
      clearTimeout(debounceTimer)
      openEchoWindow()
      wireLeftGroup()
      wireAllParams()
    })
    const disposeMutate = api.onDidMutateLayout((event) => {
      if (suppressNextMutation) {
        suppressNextMutation = false
        return
      }
      if (event.origin !== 'user') return
      // A universe switch reports `origin: 'user'` too; the suppression window keeps it out.
      if (isSavingSuppressed()) return
      scheduleSave()
    })
    // Sash drags between center groups are not mutation events.
    const disposeChange = api.onDidLayoutChange(saveUnlessEcho)

    const unsubscribeRail = useWorkbenchStore.subscribe((state, previous) => {
      if (
        state.activityExpanded !== previous.activityExpanded ||
        state.activityWidth !== previous.activityWidth
      ) {
        saveUnlessEcho()
      }
    })
    const unsubscribeDrawer = useTerminalStore.subscribe((state, previous) => {
      if (state.drawerHeight !== previous.drawerHeight) saveUnlessEcho()
    })
    const unsubscribeGraph = useKnowledgeGraphStore.subscribe((state, previous) => {
      if (state.positions !== previous.positions || state.viewport !== previous.viewport) saveUnlessEcho()
    })

    wireLeftGroup()
    wireAllParams()

    return () => {
      clearTimeout(debounceTimer)
      // This timer lives at module level and would fire into the null handle.
      cancelPendingBurstSave()
      setSaveHandle(null)
      unsubscribeRail()
      unsubscribeDrawer()
      unsubscribeGraph()
      for (const d of edgeDisposables) d.dispose()
      for (const d of paramDisposables.values()) d.dispose()
      paramDisposables.clear()
      disposeAddPanel.dispose()
      disposeRemovePanel.dispose()
      disposeFromJSON.dispose()
      disposeMutate.dispose()
      disposeChange.dispose()
    }
  }, [apiRef])
}
