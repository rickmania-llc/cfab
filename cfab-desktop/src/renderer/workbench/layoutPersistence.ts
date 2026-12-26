// The renderer-side half of LayoutStore persistence (RD d7-workbench-shell
// R5, grail Recommendation 3; handoff §3.2/§8; widened to the v3
// `WorkbenchSessionState` by d17-universe-tabs R6). Main's `LayoutStore`
// already enforces the schema-version try/catch fallback (a missing/
// corrupt/version-mismatched blob never reaches the renderer); this module
// adds the OTHER residual #341-class risk check main cannot perform
// itself -- a well-formed, current-version blob that references a
// panel-type name the CURRENT registry no longer has (the panel registry,
// R2, is a renderer-only concept) -- and owns the debounced
// save-on-user-mutation / restore-echo-suppression wiring.
//
// -- D:17 R6: what v3 changed here --
//   * The payload is the whole `WorkbenchSessionState`, so a save is
//     COMPOSED (dock blob + every universe's records + the active
//     universe + the plain-chrome rail/drawer geometry), not just
//     `api.toJSON()`.
//   * RESTORE ORDER IS A CONTRACT, not a preference: seed the
//     universeStore and the chrome stores FIRST, then `fromJSON` the dock
//     blob (which materializes the active universe), then re-assert the
//     hidden left tab header. Materializing before seeding would let a
//     panel mount against the wrong universe's records.
//   * The registry-compatibility check spans every `panelType` in every
//     universe record, not just the dock blob.
//   * The stranded-document healing (`relocateEdgeDockDocuments` +
//     `EDGE_DOCK_COMPONENTS` + `EDGE_DOCK_DEFAULT_SIZE`) is DELETED. It
//     existed for pre-fix blobs that had parked a center document inside
//     an edge dock; in the new topology only the left navigator dock
//     remains, navigators are replace-not-accumulate, and the v3 bump
//     discards every blob the healing was written for. Verified moot,
//     then removed -- per the RD's own instruction.
//   * The per-edge-group geometry subscriptions are pruned to the left
//     group (the only edge group left), and plain-chrome triggers are
//     added for the rail/drawer fields, which fire no dockview event at
//     all.
import { useEffect, type RefObject } from 'react'
import type { DockviewApi, IDockviewPanel } from 'dockview-react'
import { CURRENT_SESSION_LAYOUT_NAME, type WorkbenchSessionState } from '../../shared/ipc'
import { captureKnowledgeGraphGeometry, useKnowledgeGraphStore } from '../knowledge/knowledgeGraphStore'
import { useTerminalStore } from '../terminal/terminalStore'
import { isCenterGroup } from './centerDocument'
import { hideLeftDockTabHeader } from './edgeDocks'
import { PANEL_REGISTRY } from './panelRegistry'
import {
  cancelPendingBurstSave,
  isSaveCompositionUnsafe,
  isSavingSuppressed,
  openEchoWindow,
  runWithRestoreSuppressed,
  setSaveHandle
} from './saveSuppression'
import { UNIVERSE_KEYS, useUniverseStore } from './universeStore'
import { useWorkbenchStore } from './workbenchStore'

export { CURRENT_SESSION_LAYOUT_NAME }

/** Persist on `onDidMutateLayout` `origin:'user'` debounced ~250-500ms (RD-specified range); 350ms is the midpoint. */
const SAVE_DEBOUNCE_MS = 350

/**
 * Is `name` a panel type the CURRENT registry actually declares?
 *
 * `Object.hasOwn`, never `name in PANEL_REGISTRY` (D:17 triage, QC W-5).
 * `PANEL_REGISTRY` is built with `reduce(..., {})`, so it inherits
 * `Object.prototype` and `'__proto__' in PANEL_REGISTRY` is `true` while
 * `PANEL_REGISTRY['__proto__']` is `Object.prototype` -- not a component.
 * Nothing downstream re-checks: `isAlwaysRenderPanel` is a `Set.has` and
 * `placeCenterDocument` passes `component` straight through to
 * `api.addPanel`, which throws synchronously out of dockview's
 * `reactContentPart` (`if (!isReactComponent(this.component)) throw`).
 * There is no error boundary anywhere in this app, and for a record in an
 * INACTIVE universe the throw lands at switch time -- long after
 * `loadInitialLayout`'s fallback could have caught it, with the center
 * already emptied and `activeUniverse` already committed. `'constructor'`
 * and `'valueOf'` are worse still: they fail in React's render phase,
 * which under `createRoot` with no boundary unmounts the entire renderer.
 */
function isRegisteredPanelType(name: string): boolean {
  return Object.hasOwn(PANEL_REGISTRY, name)
}

/**
 * Is this state safe to restore? A restore referencing an unregistered
 * `contentComponent` is exactly the residual #341-class failure the
 * version-guard exists to catch (grail Recommendation 2/3).
 *
 * Since v3 this spans BOTH halves of the payload: the dock blob (the
 * active universe's materialization) and every universe record (the
 * inactive ones, which would otherwise only fail later, at switch time,
 * with the workbench already up).
 *
 * D:17 triage (QC W-4/I-5) completed the structural half. The v3 payload
 * widened 5x but the gate had grown checks for only two of its five
 * fields, and NOTHING else on the path validates: `preload/index.ts` and
 * `main/ipc/layoutHandlers.ts` are bare pass-throughs, main treats the
 * blob as opaque JSON in/out, and every store seats its slice with a bare
 * `set(...)`. The two failure modes that made this more than theoretical:
 *
 *   * `rightRail: {}` (present but empty) NEVER threw -- `undefined` landed
 *     in `boolean`/`number` fields, `composeWorkbenchState` wrote it back,
 *     `JSON.stringify` dropped the keys, and the malformed blob
 *     re-persisted itself on every save while the sash computed `NaN`.
 *     Self-sustaining, and invisible to a "does it brick?" check precisely
 *     because it never bricked.
 *   * `activeUniverse` out of range was seeded verbatim: no rail icon
 *     highlighted, and the first `switchUniverse` wrote the bogus key into
 *     the universes map, where every later compatibility check missed it
 *     because the check only ever iterates `UNIVERSE_KEYS`.
 *
 * A missing `rightRail`/`drawer` altogether was already survivable (the
 * TypeError is caught by `loadInitialLayout` and the fallback fully
 * overwrites the partial seed) -- it is checked here anyway so the failure
 * is a clean, logged fallback rather than a thrown one.
 */
export function isWorkbenchStateCompatible(state: WorkbenchSessionState): boolean {
  if (!state || typeof state !== 'object') return false
  if (!state.dock || typeof state.dock !== 'object') return false
  if (!state.universes || typeof state.universes !== 'object') return false

  // The active universe must be one of the five, or the rail highlights
  // nothing and the key leaks into the persisted map on first switch.
  if (!UNIVERSE_KEYS.includes(state.activeUniverse)) return false

  const rail = state.rightRail
  if (!rail || typeof rail !== 'object') return false
  if (typeof rail.activityExpanded !== 'boolean') return false
  if (typeof rail.activityWidth !== 'number' || !Number.isFinite(rail.activityWidth)) return false

  const drawer = state.drawer
  if (!drawer || typeof drawer !== 'object') return false
  if (typeof drawer.height !== 'number' || !Number.isFinite(drawer.height)) return false

  const dockPanels = state.dock.panels ?? {}
  const dockOk = Object.values(dockPanels).every((panel) => {
    // A `null`/non-object entry used to make this function THROW rather
    // than return false, contradicting its own contract -- benign only
    // because today's single caller happens to evaluate it inside the try
    // that already catches `fromJSON` (triage self-verification).
    if (!panel || typeof panel !== 'object') return false
    // dockview 7.0.2's deserializer PREFERS `view.content.id` over
    // `contentComponent` (`deserializer.js`: `viewData ? viewData.content.id
    // : panelData.contentComponent ?? 'unknown'`). It is a legacy read-only
    // branch -- `DockviewPanel.toJSON()` never emits `view`, and the field
    // is not even on `SerializedDockview` -- so this only guards a
    // hand-planted blob. Worth guarding anyway: unlike an unresolvable
    // `contentComponent` (which throws synchronously inside `fromJSON` and
    // so lands in the caller's catch), a prototype key reached this way
    // resolves to an inherited function that dockview-react's
    // `isReactComponent` accepts, deferring the failure to React's render
    // phase -- outside every try/catch, with no error boundary in this app,
    // which unmounts the whole renderer.
    const viewContentId = (panel as { view?: { content?: { id?: unknown } } }).view?.content?.id
    if (viewContentId !== undefined) {
      return typeof viewContentId === 'string' && isRegisteredPanelType(viewContentId)
    }
    return panel.contentComponent === undefined || isRegisteredPanelType(panel.contentComponent)
  })
  if (!dockOk) return false

  return UNIVERSE_KEYS.every((key) => {
    const record = state.universes[key]
    if (!record || typeof record !== 'object' || !Array.isArray(record.tabs)) return false
    if (record.activeId !== null && typeof record.activeId !== 'string') return false
    return record.tabs.every(
      (tab) =>
        // Every field is validated, not just `panelType` (I-5): `id` and
        // `title` reach dockview directly at switch time and `params` is
        // spread into `addPanel`. (These are defence in depth, not
        // load-bearing, for `title` specifically: this app supplies no
        // `tabComponent`/`defaultTabComponent`, so tabs render through
        // dockview-core's vanilla `DefaultTab`, which assigns
        // `textContent` -- a non-string title stringifies rather than
        // throwing. An earlier revision of this comment claimed a React
        // -child crash; that was wrong, corrected at triage
        // self-verification.)
        tab !== null &&
        typeof tab === 'object' &&
        typeof tab.id === 'string' &&
        typeof tab.title === 'string' &&
        typeof tab.params === 'object' &&
        tab.params !== null &&
        typeof tab.panelType === 'string' &&
        isRegisteredPanelType(tab.panelType)
    )
  })
}

/**
 * Applies a whole `WorkbenchSessionState` in the ORDER the restore
 * contract requires (see this module's header).
 *
 * Throws if `api.fromJSON` throws, and ALSO if `state` is missing the
 * `rightRail`/`drawer` sub-objects the seeding step dereferences -- every
 * caller treats either as "fall back". (The old contract line here claimed
 * only the first; corrected at D:17 triage, QC W-4. Callers should pass a
 * state that has been through `isWorkbenchStateCompatible`, which now
 * checks both.)
 *
 * Bracketed in the restore suppression window so the `fromJSON` burst and
 * the seeded chrome-state changes cannot schedule a save of what was just
 * read.
 */
export function applyWorkbenchState(api: DockviewApi, state: WorkbenchSessionState): void {
  runWithRestoreSuppressed(() => {
    // 1. Seed the universe model BEFORE anything materializes.
    useUniverseStore.getState().seedUniverses(state.universes, state.activeUniverse)
    // 2. Seed the plain chrome (it left dockview, so nothing in the dock
    //    blob carries it any more).
    const workbench = useWorkbenchStore.getState()
    workbench.setActivityExpanded(state.rightRail.activityExpanded)
    workbench.setActivityWidth(state.rightRail.activityWidth)
    useTerminalStore.getState().setDrawerHeight(state.drawer.height)
    // The graph panel reads this store the moment it mounts inside step 3,
    // so the seed must land here, not after.
    useKnowledgeGraphStore.getState().seed(state.knowledgeGraph)
    // 3. Materialize the active universe (left navigator + center group).
    api.fromJSON(state.dock)
    // 4. Hide the left group's tab header. LOAD-BEARING, not cosmetic
    //    belt-and-braces: dockview rebuilds an edge group from its id
    //    alone on `fromJSON`, so `header.hidden` never survives a restore
    //    (see `hideLeftDockTabHeader`'s own doc comment for the verified
    //    detail). Without this line the navigator tab strip reappears on
    //    every launch.
    hideLeftDockTabHeader(api)
    // 5. `fromJSON` detaches the active tab's content when an always-rendered
    //    tab is restored after it; opening the tab again attaches it.
    for (const group of api.groups.filter(isCenterGroup)) {
      if (group.activePanel) group.model.openPanel(group.activePanel, { skipSetGroupActive: true })
    }
  })
}

/**
 * Loads the last-saved session state on startup, falling back to
 * `fallbackState` (the caller passes the shipped v3 default,
 * `standardLayout.ts`) on ANY failure -- an IPC rejection, a blob that
 * fails the registry-compatibility check above, or `api.fromJSON` itself
 * throwing. Never lets a bad blob brick the workbench.
 *
 * A v2 blob never even reaches here: main's version check discards it and
 * resolves the shipped default instead (which is already v3-shaped).
 *
 * `isCurrent` (D:17 triage, I-10) is checked after the await: React
 * StrictMode mounts `DockLayout` twice, so two chains run and the first is
 * racing a DISPOSED api. That was self-correcting only by accident -- both
 * chains are FIFO on one IPC channel -- and it stopped being harmless at
 * v3, because `applyWorkbenchState` now writes three SHARED,
 * instance-independent Zustand stores before it ever touches the api.
 * Omitted by non-StrictMode callers, for whom it is always current.
 */
export async function loadInitialLayout(
  api: DockviewApi,
  fallbackState: WorkbenchSessionState,
  isCurrent: () => boolean = () => true
): Promise<void> {
  try {
    const loaded = await window.cfab.layout.load(CURRENT_SESSION_LAYOUT_NAME)
    if (!isCurrent()) return
    if (!isWorkbenchStateCompatible(loaded)) {
      throw new Error('stored session state failed the v3 structural / registry compatibility gate')
    }
    applyWorkbenchState(api, loaded)
    return
  } catch (err) {
    console.warn('[layout] falling back to the shipped default workbench state:', err)
  }
  if (!isCurrent()) return
  // The fallback restore gets its OWN guard: `fallbackState` is the
  // hand-authored shipped default -- and, since I-7 narrowed
  // `standardLayout.ts`'s cast to the `dock` field alone, genuinely
  // compiler-checked everywhere else, which the old wording here claimed
  // before it was true. A throw is therefore very unlikely, but the call
  // site invokes this with `void loadInitialLayout(...)` -- an
  // unguarded throw here would surface as an unhandled rejection AND would
  // reject the promise the caller chains its post-restore work onto.
  // Swallow-and-log so this function never throws.
  try {
    applyWorkbenchState(api, fallbackState)
  } catch (fallbackErr) {
    console.error('[layout] shipped fallback workbench state failed to apply:', fallbackErr)
  }
}

/**
 * Composes the full v3 payload (D:17 R6). Refreshes the ACTIVE universe's
 * record from a live capture first, so the persisted `universes` map is
 * never stale for the universe the dock is currently showing -- the dock
 * is the truth for that one, the store for the rest.
 *
 * Never call this mid-burst; `useLayoutAutoSave`'s saver asserts it.
 */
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

/**
 * Persists on `onDidMutateLayout` filtered to `origin==='user'` (debounced,
 * R5), so a `fromJSON` restore or a universe switch never triggers a save.
 * `onDidLayoutFromJSON` ALSO unconditionally suppresses the very next
 * mutate event regardless of its reported origin (belt-and-suspenders --
 * the "restore echo" the RD names explicitly).
 *
 * D:17 R6 adds the two trigger sources that fire NO dockview event at all,
 * because their chrome is no longer in dockview: the right rail's
 * expanded/width state and the drawer's height.
 */
export function useLayoutAutoSave(apiRef: RefObject<DockviewApi | null>): void {
  useEffect(() => {
    const api = apiRef.current
    if (!api) return

    let debounceTimer: ReturnType<typeof setTimeout> | undefined
    let suppressNextMutation = false

    /** Composes + writes the current session state immediately -- the post-switch save's own entry point. */
    const saveNow = (): void => {
      clearTimeout(debounceTimer)
      // The invariant, asserted where it matters: a burst's trailing save
      // is scheduled for AFTER the burst, so this must never observe one
      // in flight.
      if (isSaveCompositionUnsafe()) return
      // I-2: previously a bare `void ...save(...)`. A rejection had no
      // handler anywhere (LayoutStore.save has no try/catch, deliberately
      // unlike load, and the renderer installs no `unhandledrejection`
      // listener), so a failing session save was invisible. Still
      // fire-and-forget and still unretried -- the next mutation composes a
      // full live snapshot anyway -- but no longer silent.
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

    // Publish this instance's immediate-save entry point for the burst
    // seam. Re-published on every mount, so a StrictMode remount hands the
    // seam the LIVE api's saver.
    setSaveHandle({ saveNow })

    // Geometry changes -- sash resizes and the rail-driven collapse-expand
    // -- never fire `onDidMutateLayout` at all: dockview brackets only
    // STRUCTURAL mutations (add/remove/move/load/clear) with that event.
    // Worse, the left dock lives in the SHELL's split-views outside the
    // dockview grid, so the component-level `onDidLayoutChange` never sees
    // its geometry either (found via e2e M-4/M-11: "resize a dock, collapse
    // one" was never persisted until a later structural move happened to
    // force a save). Subscribe the left group's own collapsed/dimension
    // events instead, re-wired after every `fromJSON` since a restore may
    // hand back a new group instance. Pruned to the LEFT group at D:17 R6 --
    // it is the only edge group left.
    let edgeDisposables: Array<{ dispose(): void }> = []
    const wireLeftGroup = (): void => {
      for (const d of edgeDisposables) d.dispose()
      edgeDisposables = []
      const group = api.getEdgeGroup('left')
      if (!group) return
      edgeDisposables.push(group.onDidCollapsedChange(saveUnlessEcho))
      edgeDisposables.push(group.onDidDimensionsChange(saveUnlessEcho))
    }

    // A panel's `updateParameters` write-through (the tab/selection state
    // the overview and detail panels keep in params) fires only that
    // panel's own event -- nothing in the component-level streams below --
    // so on its own it never persisted until some later structural save.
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
      // A restore emits a BURST of change/dimension events (not exactly
      // one, so the one-shot mutate suppression can't cover it), and the
      // burst may begin before this event lands -- cancel any save it
      // already scheduled and suppress the remainder by the shared window.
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
      // A universe switch's add/removePanel burst reports `origin:'user'`
      // too (dockview's default) -- the shared window is what keeps it out
      // of the save stream.
      if (isSavingSuppressed()) return
      scheduleSave()
    })
    // Component-level catch-all for the center grid's own geometry (sash
    // drags between center groups), which the mutate stream also misses.
    const disposeChange = api.onDidLayoutChange(saveUnlessEcho)

    // The plain-chrome triggers (D:17 R4/R5): the activity panel's
    // expanded/width and the drawer's height are Zustand state now, not
    // dockview geometry, so nothing in the dockview event stream would
    // ever persist them.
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
      // I-8: the module-level post-burst timer is this hook's to cancel
      // too -- it would otherwise fire into the null handle set below.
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
