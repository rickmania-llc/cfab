// The `<DockviewReact>` shell (RD d7-workbench-shell R1, grail Theme 5 +
// Recommendation 1; plan pin 10). This file is built incrementally across
// that feature's Implementation Order -- R1 proved the v7
// package/import/CSS-path correction with the smallest possible shell (one
// placeholder panel, no registry, no edge docks, no persistence); later
// requirements extended the SAME file: R9 (StrictMode guard discipline --
// see `strictModeGuard.ts` for the full analysis), R2 (the real panel
// registry), R3 (edge docks), R5 (LayoutStore persistence + startup
// restore), R10 (floating-group config / no-popout confirmation).
//
// -- D:17 (universe tabs) --
// The dock's surface shrank to the LEFT navigator dock + the center group:
// the right (activity) and bottom (terminal) docks are retired into plain
// React chrome mounted by `App.tsx`. With them went R4's maximize-center
// keybinding (`maximizeCenter.ts`, deleted -- "all three docks collapsed"
// is not a state that survives having one dock) and R3's collapse chevron
// (`EdgeDockCollapseChevron.tsx`, deleted -- it only ever rendered for the
// right/bottom docks). The startup restore now applies a whole
// `WorkbenchSessionState` (v3) rather than a bare dock blob, and re-asserts
// the left group's hidden tab header once it settles.
//
// Every piece of imperative wiring this file adds against the dockview API
// runs through `runOncePerInstance` (`strictModeGuard.ts`) rather than
// re-deriving its own ad-hoc guard. Anything NOT scoped to the dockview API
// itself (e.g. a `window` keydown listener) uses a plain `useEffect` +
// cleanup instead -- see that module's doc comment for why the two cases
// need different treatment.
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
      // The shipped fallback for a first run (nothing saved yet), a
      // registry-incompatible stored blob, or a v2 blob (discarded once by
      // the schema bump) is the standard workbench state -- the one fixed
      // arrangement the app has now that the perspective system is gone
      // (`standardLayout.ts`).
      //
      // `loadInitialLayout` never throws (it internally guards both the
      // restore and the fallback), so the `finally` below always runs after
      // the state is in place. `fromJSON` rebuilds the left edge group from
      // the blob, so the hidden tab header is re-asserted there too --
      // inside `applyWorkbenchState`, which owns the whole restore order.
      //
      // D:17 triage (QC W-3): the guard opens HERE, before the load is
      // kicked off, and closes in a `finally` so the fallback path releases
      // it too. Between these two lines lies an await during which the
      // stores are unseeded, and the left group's very first dimension
      // event -- which fires about one frame after mount, unconditionally --
      // would otherwise arm a save that composed `emptyUniverses()` over
      // all five of the user's universes.
      beginRestore()
      void loadInitialLayout(api, STANDARD_WORKBENCH_STATE, () => apiRef.current === api).finally(
        endRestore
      )
      // Published to the Zustand store (R6) so sibling chrome outside this
      // component's own subtree -- ActivityRail, RightRail, StatusBar --
      // can reach the live api without prop-drilling a ref through App.tsx.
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
      // The standard layout's structure is FIXED: no dragging tabs into
      // new splits or between groups, no floating groups. Users vary the
      // arrangement only through sash resizes, left-dock collapse, and
      // opening/closing center tabs (all of which the session auto-save
      // still persists). Popout windows remain unbuilt -- this component
      // never sets `popoutUrl`/`nonce` and never calls `addPopoutGroup`;
      // the Command Center (W2) is a separate `BrowserWindow`
      // (`windows.openCommandCenter()`), never a Dockview popout group.
      disableDnd={true}
      disableFloatingGroups={true}
    />
  )
}

export default DockLayout
