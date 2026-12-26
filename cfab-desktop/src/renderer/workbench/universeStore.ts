// universeStore (RD d17-universe-tabs R2) -- the per-universe center tab
// sets and the `switchUniverse` action that materializes them.
//
// -- The model --
// The workbench stops being ONE flat pool of dockview tabs and becomes five
// universe-scoped tab SETS over a single locked center group. The dock is
// the source of truth for the ACTIVE universe (normal tab
// opens/closes/reorders/activations stay dockview-native and never touch
// this store); this store is the source of truth for the INACTIVE ones. It
// materializes only at two boundaries: a switch, and a save (R6).
//
// -- Why capture -> close -> recreate is lossless --
// Two invariants the app already established (D:7) make universe switching
// a params-only mechanic rather than state migration:
//   1. The dock is LOCKED (`disableDnd`/`disableFloatingGroups`,
//      `DockLayout.tsx`), so the center is a single tab group.
//   2. Every center panel is STATELESS and param-driven -- `params` is
//      identity plus panel-local view state written back through
//      `api.updateParameters`, so `panel.params` is always current and a
//      tab is fully described by `{panelType, params, title}`.
// A captured record therefore recreates through the same registry/addPanel
// path the panel was opened with, and the recreated panel re-fetches its
// live data from its identity params on mount. NEVER copy fetched data into
// a record (D:7's `params`=identity/store=truth rule) -- a universe
// revisited after a long absence shows FRESH data by construction, which is
// the intent, not a cache to add.
//
// -- The switch is dockview-API-synchronous --
// Capture/close/recreate is a plain synchronous sequence: there is no async
// gap in which a stray open could land in the wrong universe. Keep it that
// way -- R3's ordering contract ("`switchUniverse` then `openDocument` in
// the same tick") depends on it.
import { create } from 'zustand'
import type { DockviewApi } from 'dockview-react'
import type { UniverseKey, UniverseRecord, UniverseTabRecord } from '../../shared/ipc'
import { swapLeftNavigator } from './navigatorSwap'
import { centerGroupPanels, placeCenterDocument } from './centerDocument'
import { runWithSwitchSuppressed } from './saveSuppression'

// `UniverseKey`/`UniverseRecord`/`UniverseTabRecord` are single-sourced in
// `shared/ipc.ts` (D:17 R6) because they are part of the persisted v3
// payload -- main and renderer must agree on them by construction. Re-
// exported here so consumers of the universe model keep one import site.
export type { UniverseKey, UniverseRecord, UniverseTabRecord } from '../../shared/ipc'

/**
 * The five universes, in ActivityRail order -- the one place the key set is
 * enumerated at RUNTIME (the type is single-sourced in `shared/ipc.ts`).
 *
 * The `satisfies` gate is load-bearing (D:17 triage, I-6). Typed as a bare
 * `readonly UniverseKey[]`, a sixth universe added to the type would
 * compile clean HERE while `emptyUniverses()` and `NAVIGATOR_REGISTRY_NAMES`
 * (both `Record<UniverseKey, ...>`) correctly errored -- and because
 * `isWorkbenchStateCompatible` iterates THIS array, the new universe's
 * persisted records would silently skip validation entirely. The tuple
 * literal plus the exhaustiveness assertion below makes the omission a
 * compile error, matching the gate `PANEL_UNIVERSE_OWNERS` already carries.
 */
export const UNIVERSE_KEYS = ['knowledge', 'planning', 'factory', 'agents', 'code'] as const satisfies
  readonly UniverseKey[]

/**
 * Compile-time exhaustiveness. The two halves catch opposite mistakes and
 * both are needed: `satisfies readonly UniverseKey[]` above rejects an
 * EXTRA or typo'd entry (which would make `state.universes[key]` undefined
 * and fail every persisted state forever -- a permanent silent fallback to
 * the shipped default on every launch), and the `Exclude` below rejects an
 * OMITTED one.
 */
type UniverseKeysAreExhaustive = Exclude<UniverseKey, (typeof UNIVERSE_KEYS)[number]> extends never
  ? true
  : never
const _universeKeysAreExhaustive: UniverseKeysAreExhaustive = true
void _universeKeysAreExhaustive

export function emptyUniverseRecord(): UniverseRecord {
  return { tabs: [], activeId: null }
}

function emptyUniverses(): Record<UniverseKey, UniverseRecord> {
  return {
    knowledge: emptyUniverseRecord(),
    planning: emptyUniverseRecord(),
    factory: emptyUniverseRecord(),
    agents: emptyUniverseRecord(),
    code: emptyUniverseRecord()
  }
}

interface UniverseStoreState {
  /** Every universe's remembered tab set. The ACTIVE universe's entry is refreshed from the live dock at switch-away time and at save time -- between those boundaries it is deliberately stale (the dock is the truth). */
  universes: Record<UniverseKey, UniverseRecord>
  /**
   * The active universe -- the rail's selected icon, the left dock's
   * navigator, and the materialized center tab set, all one value. Lives
   * HERE (not in `workbenchStore`, which keeps the `dockviewApi` handle and
   * `pendingCodeRoot`) so the universe model has exactly one home; R1's
   * `workbenchStore.activeUniverse` was the thin intermediate this replaces.
   * Persisted as v3's `activeUniverse`, and seeded back BEFORE the dock
   * materializes on restore (R6).
   */
  activeUniverse: UniverseKey
  /** Refreshes the ACTIVE universe's record from the live dock (used at switch-away time and, R6, before every composed save). */
  captureActiveUniverse: (api: DockviewApi) => void
  /** Capture -> close -> recreate. A no-op (beyond ensuring the navigator is present) when `universe` is already active. */
  switchUniverse: (api: DockviewApi, universe: UniverseKey) => void
  /** R6 restore: seeds every record + the active universe from a persisted `WorkbenchSessionState`, BEFORE the dock's `fromJSON` materializes the active one. */
  seedUniverses: (universes: Record<UniverseKey, UniverseRecord>, activeUniverse: UniverseKey) => void
}

/**
 * Snapshots the live center tab set. Reads `panel.view.contentComponent`
 * (the public `IDockviewPanelModel` member -- the same name dockview
 * serializes as `contentComponent`) and `panel.params` verbatim, so a
 * record is exactly what `placeCenterDocument` needs to rebuild the tab.
 */
export function captureUniverseRecord(api: DockviewApi): UniverseRecord {
  const panels = centerGroupPanels(api)
  const tabs: UniverseTabRecord[] = panels.map((panel) => ({
    id: panel.id,
    panelType: panel.view.contentComponent,
    params: { ...(panel.params ?? {}) },
    title: panel.title ?? panel.id
  }))
  const ids = new Set(tabs.map((tab) => tab.id))
  // The globally-active panel is the best answer, but it may be the left
  // navigator (a rail click activates it) -- fall back to each center
  // group's own active view before giving up.
  const candidates = [api.activePanel?.id, ...api.groups.map((group) => group.activePanel?.id)]
  const activeId = candidates.find((id): id is string => !!id && ids.has(id)) ?? null
  return { tabs, activeId }
}

/** Closes every center document, leaving the left navigator (and any other edge dock) untouched. */
function closeCenterDocuments(api: DockviewApi): void {
  for (const panel of centerGroupPanels(api)) api.removePanel(panel)
}

/**
 * Rebuilds `record`'s tabs, in recorded order, through the exact placement
 * path a fresh open uses (`placeCenterDocument` -- center placement,
 * `ALWAYS_RENDER_PANEL_NAMES` -> `renderer:'always'`), then activates the
 * recorded active tab. An empty record leaves the center empty, which
 * renders `EmptyWatermark` -- the correct rendering for the Agents
 * universe, not an error (Pinned Decision 5).
 */
function recreateUniverse(api: DockviewApi, record: UniverseRecord): void {
  for (const tab of record.tabs) {
    placeCenterDocument(api, {
      id: tab.id,
      component: tab.panelType,
      params: tab.params,
      title: tab.title
    })
  }
  // A DANGLING `activeId` used to be swallowed silently (D:17 triage,
  // I-4): `api.getPanel(id)?.api.setActive()` simply did nothing, leaving
  // whichever tab dockview happened to add last as the active one. That is
  // unreachable from a live capture, but `seedUniverses` records come from
  // disk, so a hand-edited or truncated blob restores a universe focused on
  // an arbitrary tab. Fall back to the FIRST tab in recorded tab-bar order
  // -- deterministic, and the same tab the user would see if the record had
  // simply carried no active id at all.
  const activePanel = record.activeId ? api.getPanel(record.activeId) : undefined
  if (activePanel) {
    activePanel.api.setActive()
    return
  }
  const firstTab = record.tabs[0]
  if (firstTab) api.getPanel(firstTab.id)?.api.setActive()
}

export const useUniverseStore = create<UniverseStoreState>((set, get) => ({
  universes: emptyUniverses(),
  activeUniverse: 'planning',

  captureActiveUniverse: (api) => {
    const { activeUniverse, universes } = get()
    set({ universes: { ...universes, [activeUniverse]: captureUniverseRecord(api) } })
  },

  switchUniverse: (api, universe) => {
    const { activeUniverse, universes } = get()

    if (universe === activeUniverse) {
      // Same universe: no tab set churn at all -- just make sure the
      // navigator is present and visible (a StatusBar click-through or a
      // same-universe entity open lands here).
      swapLeftNavigator(api, universe)
      expandLeftDock(api)
      return
    }

    // ONE suppression bracket around the whole burst: no save is ever
    // composed mid-switch, and exactly one save is scheduled for after it
    // settles (`layoutPersistence.ts`).
    runWithSwitchSuppressed(() => {
      const outgoing = captureUniverseRecord(api)
      closeCenterDocuments(api)

      const incoming = universes[universe] ?? emptyUniverseRecord()
      set({
        universes: { ...universes, [activeUniverse]: outgoing },
        activeUniverse: universe
      })

      swapLeftNavigator(api, universe)
      recreateUniverse(api, incoming)
      expandLeftDock(api)
    })
  },

  seedUniverses: (universes, activeUniverse) => set({ universes, activeUniverse })
}))

/** Switching universe while the left dock is collapsed would hide the very navigator the switch selected. */
function expandLeftDock(api: DockviewApi): void {
  const leftGroup = api.getEdgeGroup('left')
  if (leftGroup?.isCollapsed()) leftGroup.expand()
}

/**
 * The module-level `switchUniverse(api, key)` every chrome surface calls
 * (the rail, StatusBar click-throughs, R3's cross-universe routing) --
 * `navigatorSwap.ts`'s R1 thin version re-homed here with the same
 * signature, now performing the full capture -> close -> recreate.
 */
export function switchUniverse(api: DockviewApi, universe: UniverseKey): void {
  useUniverseStore.getState().switchUniverse(api, universe)
}

/** The active universe, read imperatively (outside a React subscription) -- R3's owner comparison and R6's save composition both need it. */
export function getActiveUniverse(): UniverseKey {
  return useUniverseStore.getState().activeUniverse
}
