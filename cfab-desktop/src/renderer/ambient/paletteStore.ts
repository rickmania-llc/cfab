// State of the command palette. Nothing here is saved to disk.
import { create } from 'zustand'
import type { EntityRef } from '../../shared/entity'

/** One step of a chain, such as "switch branch" and then the branch list. */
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
  /** Picking a recent action starts its flow again; it does not repeat the old target. */
  actionId: string
  label: string
  timestamp: number
}

export type RecentItem = RecentEntityItem | RecentActionItem

const MAX_RECENTS = 10

interface PaletteState {
  isOpen: boolean
  /** What had the focus when it opened, and gets it back. Null once a page was opened from it. */
  hadFocus: Element | null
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
  /** Goes back one level of a chained picker. */
  popPicker: () => void
  /** Drops every level, once the chain has finished. */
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
  hadFocus: null,
  query: '',
  activeRowId: null,
  recentItems: [],
  pickerStack: [],

  open: () => set({ isOpen: true, hadFocus: document.activeElement }),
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
