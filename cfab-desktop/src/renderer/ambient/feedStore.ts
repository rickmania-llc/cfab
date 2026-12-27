// What the activity feed shows: the entries, the buffer filled while paused, the domain filters and follow mode.
// `useActivityIngest` pushes into it. Entries arrive already classified and coalesced.
import { create } from 'zustand'
import type { ActivityEntry } from '../../shared/types/topics'

export type FeedDomain = 'knowledge' | 'planning' | 'factory' | 'branch'

export const ALL_FEED_DOMAINS: readonly FeedDomain[] = ['knowledge', 'planning', 'factory', 'branch']

export interface FeedEntryItem {
  kind: 'entry'
  id: string
  /** `null` when no filter chip covers the topic; the filters never hide such an entry. */
  domain: FeedDomain | null
  entry: ActivityEntry
}

export interface FeedDividerItem {
  kind: 'divider'
  id: string
  timestamp: number
}

export type FeedItem = FeedEntryItem | FeedDividerItem

/** The visible and the pending list are each capped, so that a long session does not grow without limit. */
const MAX_BUFFER = 300

let nextItemId = 0
function makeItemId(prefix: 'entry' | 'divider'): string {
  nextItemId += 1
  return `${prefix}-${nextItemId}`
}

/** The filter chip a topic belongs to, or `null`. */
export function domainForTopic(topic: string): FeedDomain | null {
  if (topic === 'branch') return 'branch'
  if (topic.startsWith('knowledge')) return 'knowledge'
  if (topic.startsWith('planning')) return 'planning'
  if (topic.startsWith('factory')) return 'factory'
  return null
}

export function createFeedEntryItem(entry: ActivityEntry): FeedEntryItem {
  return { kind: 'entry', id: makeItemId('entry'), domain: domainForTopic(entry.topic), entry }
}

/** The line drawn where the active branch changed. */
export function createFeedDividerItem(timestamp: number = Date.now()): FeedDividerItem {
  return { kind: 'divider', id: makeItemId('divider'), timestamp }
}

function trim(items: readonly FeedItem[]): FeedItem[] {
  return items.length > MAX_BUFFER ? items.slice(0, MAX_BUFFER) : [...items]
}

interface FeedState {
  /** Visible items, newest-first. */
  items: FeedItem[]
  /** Buffered-while-paused items, newest-first -- flushed into `items` on resume. */
  pending: FeedItem[]
  paused: boolean
  activeFilters: ReadonlySet<FeedDomain>
  followMode: boolean
  expandedIds: ReadonlySet<string>
  /** Returns `false` when the item was buffered because the feed is paused. */
  pushItem: (item: FeedItem) => boolean
  setPaused: (paused: boolean) => void
  toggleFilter: (domain: FeedDomain) => void
  setFollowMode: (on: boolean) => void
  toggleExpanded: (id: string) => void
  /** For tests. */
  reset: () => void
}

export const useFeedStore = create<FeedState>((set, get) => ({
  items: [],
  pending: [],
  paused: false,
  activeFilters: new Set(ALL_FEED_DOMAINS),
  followMode: false,
  expandedIds: new Set(),

  pushItem: (item) => {
    const { paused } = get()
    if (paused) {
      set((state) => ({ pending: trim([item, ...state.pending]) }))
      return false
    }
    set((state) => ({ items: trim([item, ...state.items]) }))
    return true
  },

  setPaused: (paused) => {
    if (!paused) {
      set((state) => ({
        paused: false,
        items: trim([...state.pending, ...state.items]),
        pending: []
      }))
      return
    }
    set({ paused: true })
  },

  toggleFilter: (domain) =>
    set((state) => {
      const next = new Set(state.activeFilters)
      if (next.has(domain)) next.delete(domain)
      else next.add(domain)
      return { activeFilters: next }
    }),

  setFollowMode: (on) => set({ followMode: on }),

  toggleExpanded: (id) =>
    set((state) => {
      const next = new Set(state.expandedIds)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return { expandedIds: next }
    }),

  reset: () =>
    set({
      items: [],
      pending: [],
      paused: false,
      activeFilters: new Set(ALL_FEED_DOMAINS),
      followMode: false,
      expandedIds: new Set()
    })
}))
