// paletteStore -- the Zustand client-state store backing the CommandPalette
// (RD d14-ambient-layer R2/R4; handoff §3.3 "Zustand for client state").
// Owns exactly what the RD names: `isOpen`, the query string, the active
// row id (keyboard-traversal cursor across every visible row, flattened
// across groups), a recent-items history, and the chained-picker stack.
//
// The palette is chrome, not a panel (Decision 6) -- this store has no
// Dockview registry entry, no perspective serialization, and nothing here
// is ever persisted to disk.
import { create } from 'zustand'
import type { EntityRef } from '../../shared/entity'

/** A single step in the chained-picker stack (RD R2's "switch-branch → the branch list"). Generic over WHAT is being picked (branch/epic/feature/run) -- every concrete chain (`actionRegistry.ts`) supplies its own `items`/`onSelect`/`onSubmit`, so this store owns only the traversal mechanics, never a domain-specific picker shape. */
export type ChainedPicker =
  | {
      kind: 'list'
      title: string
      items: readonly { id: string; label: string; hint?: string }[]
      onSelect: (id: string) => void
    }
  | {
      kind: 'prompt'
      title: string
      placeholder?: string
      submitLabel?: string
      onSubmit: (value: string) => void
    }

export interface RecentEntityItem {
  kind: 'entity'
  id: string
  label: string
  ref: EntityRef
  timestamp: number
}

export interface RecentActionItem {
  kind: 'action'
  id: string
  /** The `actionRegistry.ts` action id -- re-activating a recent action jumps back into that action's own flow fresh, it never replays the exact prior target/mutation verbatim. */
  actionId: string
  label: string
  timestamp: number
}

export type RecentItem = RecentEntityItem | RecentActionItem

const MAX_RECENTS = 10

interface PaletteState {
  isOpen: boolean
  query: string
  activeRowId: string | null
  recentItems: readonly RecentItem[]
  pickerStack: readonly ChainedPicker[]
  open: () => void
  close: () => void
  toggle: () => void
  setQuery: (query: string) => void
  setActiveRowId: (id: string | null) => void
  pushPicker: (picker: ChainedPicker) => void
  /** Pops one level (Esc's "back out of a chained picker one level", R2). */
  popPicker: () => void
  /** Clears the whole stack -- used once a chain's terminal step (a selection, a submit) has fired. */
  clearPickers: () => void
  addRecentEntity: (ref: EntityRef, label: string) => void
  addRecentAction: (actionId: string, label: string) => void
}

function pushRecent(items: readonly RecentItem[], next: RecentItem, dedupeKey: (item: RecentItem) => string): RecentItem[] {
  const key = dedupeKey(next)
  const withoutDupe = items.filter((item) => dedupeKey(item) !== key)
  return [next, ...withoutDupe].slice(0, MAX_RECENTS)
}

let nextRecentId = 0
function makeRecentId(): string {
  nextRecentId += 1
  return `recent-${nextRecentId}`
}

export const usePaletteStore = create<PaletteState>((set, get) => ({
  isOpen: false,
  query: '',
  activeRowId: null,
  recentItems: [],
  pickerStack: [],

  open: () => set({ isOpen: true }),
  close: () =>
    set({
      isOpen: false,
      query: '',
      activeRowId: null,
      pickerStack: []
    }),
  toggle: () => (get().isOpen ? get().close() : get().open()),

  setQuery: (query) => set({ query, activeRowId: null }),
  setActiveRowId: (id) => set({ activeRowId: id }),

  pushPicker: (picker) => set((state) => ({ pickerStack: [...state.pickerStack, picker] })),
  popPicker: () => set((state) => ({ pickerStack: state.pickerStack.slice(0, -1) })),
  clearPickers: () => set({ pickerStack: [] }),

  addRecentEntity: (ref, label) =>
    set((state) => ({
      recentItems: pushRecent(
        state.recentItems,
        { kind: 'entity', id: makeRecentId(), label, ref, timestamp: Date.now() },
        (item) => (item.kind === 'entity' ? JSON.stringify(item.ref) : `action:${item.actionId}`)
      )
    })),

  addRecentAction: (actionId, label) =>
    set((state) => ({
      recentItems: pushRecent(
        state.recentItems,
        { kind: 'action', id: makeRecentId(), actionId, label, timestamp: Date.now() },
        (item) => (item.kind === 'action' ? `action:${item.actionId}` : JSON.stringify(item.ref))
      )
    }))
}))
