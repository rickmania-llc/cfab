// feedStore -- the Zustand client-state store backing the activity-feed
// (RD d14-ambient-layer R1; handoff §3.3 "Zustand for client state"): the
// paused flag + pending buffer, the visible item list, the active domain
// filters, and the follow-mode flag. `ActivityFeed.tsx` is the ONLY
// consumer that pushes into this store (from its `activity:entry`/
// `store:reloaded` subscriptions); `FeedHeader.tsx` reads/toggles the
// filter/follow/pause state; `FeedEntry.tsx` reads/toggles a single item's
// expanded flag.
//
// The feed RENDERS D:4's already-classified, already-coalesced stream --
// it never classifies or coalesces (Decision 5). This store's own job is
// purely presentational bookkeeping: what's currently visible, what's
// buffered while paused, which domains are filtered in, and whether
// follow-mode should auto-open the next entry.
import { create } from 'zustand'
import type { ActivityEntry } from '../../shared/types/topics'

export type FeedDomain = 'knowledge' | 'planning' | 'factory' | 'branch'

export const ALL_FEED_DOMAINS: readonly FeedDomain[] = ['knowledge', 'planning', 'factory', 'branch']

export interface FeedEntryItem {
  kind: 'entry'
  id: string
  /** `null` for a topic none of the four filter chips cover (e.g. a bare `file:`/`source:` topic) -- such an entry is never excluded by the domain filter set. */
  domain: FeedDomain | null
  entry: ActivityEntry
}

export interface FeedDividerItem {
  kind: 'divider'
  id: string
  timestamp: number
}

export type FeedItem = FeedEntryItem | FeedDividerItem

/** Hard cap on the visible + pending buffers combined (per list) -- an activity feed is a live tail, not an unbounded log; a long-running session must not grow this without limit (plan Cross-Cutting Concerns -- Performance, mirroring the `NotificationRecord` bounded-ring discipline R3 applies main-side). */
const MAX_BUFFER = 300

let nextItemId = 0
function makeItemId(prefix: 'entry' | 'divider'): string {
  nextItemId += 1
  return `${prefix}-${nextItemId}`
}

/** Classifies a topic string into a FeedHeader filter domain (component-catalog §9.1's Knowledge/Planning/Factory/Branch chips). `null` for anything the four chips don't cover. */
export function domainForTopic(topic: string): FeedDomain | null {
  if (topic === 'branch') return 'branch'
  if (topic.startsWith('knowledge')) return 'knowledge'
  if (topic.startsWith('planning')) return 'planning'
  if (topic.startsWith('factory')) return 'factory'
  return null
}

/** Builds a `FeedEntryItem` from a raw `activity:entry` payload -- the one place an incoming `ActivityEntry` gets its stable item id + domain classification. */
export function createFeedEntryItem(entry: ActivityEntry): FeedEntryItem {
  return { kind: 'entry', id: makeItemId('entry'), domain: domainForTopic(entry.topic), entry }
}

/** Builds a `FeedDividerItem` for the branch-switch boundary (RD R1's BranchDivider). Only inserted on an ACTUAL `active_branch` change (D:14), not a routine same-branch reload. */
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
  /** Queues `item` -- into `items` when live, into `pending` while paused. Returns `true` when it landed live (the caller's cue to run follow-mode auto-open), `false` when buffered. */
  pushItem: (item: FeedItem) => boolean
  setPaused: (paused: boolean) => void
  toggleFilter: (domain: FeedDomain) => void
  setFollowMode: (on: boolean) => void
  toggleExpanded: (id: string) => void
  /** Test/dev-only reset -- not called by any production path. */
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
      // Resume: flush whatever buffered while paused back to the front of
      // the visible list, newest-first, then clear the pending buffer.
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
