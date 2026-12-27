// The center tab set of each universe. The dock holds the truth for the active universe; this store holds the
// others. A record keeps only panel type, params and title, never fetched data, so a panel re-reads on return.
// A switch is synchronous on purpose: `openDocument` may run in the same tick and must land in the new universe.
import { create } from 'zustand'
import type { DockviewApi } from 'dockview-react'
import type { UniverseKey, UniverseRecord, UniverseTabRecord } from '../../shared/ipc'
import { swapLeftNavigator } from './navigatorSwap'
import { centerGroupPanels, placeCenterDocument } from './centerDocument'
import { runWithSwitchSuppressed } from './saveSuppression'

// Declared in `shared/ipc.ts` because they are part of the persisted layout.
export type { UniverseKey, UniverseRecord, UniverseTabRecord } from '../../shared/ipc'

/** In ActivityRail order. Saved layouts are validated by iterating this list, so it must hold every key. */
export const UNIVERSE_KEYS = ['knowledge', 'planning', 'factory', 'agents', 'code'] as const satisfies
  readonly UniverseKey[]

/** Fails to compile if `UNIVERSE_KEYS` omits a universe; `satisfies` above catches an extra or misspelled one. */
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
  /** The active universe's entry is stale until a switch or a save captures it from the dock. */
  universes: Record<UniverseKey, UniverseRecord>
  /** The rail's selected icon, the left dock's navigator and the center tab set all follow this one value. */
  activeUniverse: UniverseKey
  captureActiveUniverse: (api: DockviewApi) => void
  /** When `universe` is already active, only makes sure its navigator is shown. */
  switchUniverse: (api: DockviewApi, universe: UniverseKey) => void
  /** Seeds from a saved layout; call before the dock's `fromJSON`. */
  seedUniverses: (universes: Record<UniverseKey, UniverseRecord>, activeUniverse: UniverseKey) => void
}

/** A snapshot holding what `placeCenterDocument` needs to rebuild each tab. */
export function captureUniverseRecord(api: DockviewApi): UniverseRecord {
  const panels = centerGroupPanels(api)
  const tabs: UniverseTabRecord[] = panels.map((panel) => ({
    id: panel.id,
    panelType: panel.view.contentComponent,
    params: { ...(panel.params ?? {}) },
    title: panel.title ?? panel.id
  }))
  const ids = new Set(tabs.map((tab) => tab.id))
  // The globally active panel may be the left navigator (a rail click activates it), so fall back to each
  // group's own active panel.
  const candidates = [api.activePanel?.id, ...api.groups.map((group) => group.activePanel?.id)]
  const activeId = candidates.find((id): id is string => !!id && ids.has(id)) ?? null
  return { tabs, activeId }
}

function closeCenterDocuments(api: DockviewApi): void {
  for (const panel of centerGroupPanels(api)) api.removePanel(panel)
}

/** Rebuilds the tabs in order. An empty record leaves the center empty, which shows `EmptyWatermark`. */
function recreateUniverse(api: DockviewApi, record: UniverseRecord): void {
  for (const tab of record.tabs) {
    placeCenterDocument(api, {
      id: tab.id,
      component: tab.panelType,
      params: tab.params,
      title: tab.title
    })
  }
  // `activeId` comes from disk and may name no tab; the first tab is then activated.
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
      swapLeftNavigator(api, universe)
      expandLeftDock(api)
      return
    }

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

/** For callers outside React, such as the rail and status bar click-throughs. */
export function switchUniverse(api: DockviewApi, universe: UniverseKey): void {
  useUniverseStore.getState().switchUniverse(api, universe)
}

export function getActiveUniverse(): UniverseKey {
  return useUniverseStore.getState().activeUniverse
}
