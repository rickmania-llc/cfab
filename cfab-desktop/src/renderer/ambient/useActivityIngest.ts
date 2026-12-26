// useActivityIngest (D:17 triage, QC W-1) -- the activity feed's INGEST,
// lifted out of the `ActivityFeed` component and mounted at the app root.
//
// -- Why this had to move --
// D:14 owned these two subscriptions inside `ActivityFeed`'s own effect,
// which was correct while the feed lived in the RIGHT EDGE DOCK: collapsing
// a dockview edge group is a SIZE constraint, never a visibility flip, so
// the panel stayed mounted and kept ingesting through every hide path (the
// retired `TerminalPanel` wrote that same fact down for itself in
// `useOwnGroupCollapsed`). D:17 R4 re-homed the feed into plain chrome
// whose collapse is `if (!expanded) return null` -- a real unmount. That
// turned the rail's Activity toggle into a kill switch for the app's ONLY
// `activity:entry` subscriber: main does no replay or backfill for that
// channel (`WatcherService` -> `subscriptions.ts` is a bare
// `webContents.send` loop with no ring), the feed fetches no backlog on
// mount, and `activityExpanded` is PERSISTED -- so one collapse yielded a
// feed that was dead for that session and every session after it.
//
// -- Why the app root, and why a store --
// The fix is the general one QC's regression-risk section asks for:
// subscriptions belong to stores, components are pure renderers. Ingest now
// runs for the whole app lifetime and pushes into `feedStore`, which
// already owns the bounded `MAX_BUFFER` ring, so a collapsed panel now
// merely stops RENDERING a feed that kept filling -- which is what
// "collapse" always meant. FollowMode and branch dividers keep working
// while collapsed for the same reason.
import { useEffect } from 'react'
import type { ActivityEntry } from '../../shared/types/topics'
import type { StoreReloadedPayload } from '../../shared/ipc'
import { openEntity } from '../workbench/openEntity'
import { runWithoutUniverseSwitch } from '../workbench/openDocument'
import { useWorkbenchStore } from '../workbench/workbenchStore'
import { toChipEntityRef } from './entityRefAdapter'
import { createFeedDividerItem, createFeedEntryItem, useFeedStore } from './feedStore'

/**
 * Subscribes the full classified `activity:entry` stream (D:4 R7) plus the
 * global `store:reloaded` boundary, for the lifetime of the app root.
 * Mounted exactly once, in `App.tsx`, alongside `useStoreReloaded()` and
 * `useNotificationNavigate()` -- the same app-root-singleton convention
 * D:7 R8 established ("the shell owns subscribing to store:reloaded").
 *
 * Never a single `topic:<name>`, never raw fs events, never a poll -- both
 * events ride `window.cfab.events.on`, unchanged from D:14.
 */
export function useActivityIngest(): void {
  useEffect(() => {
    function handleActivityEntry(entry: ActivityEntry): void {
      const item = createFeedEntryItem(entry)
      const landedLive = useFeedStore.getState().pushItem(item)
      // FollowMode (RD d14 R1): auto-open the newest artifact as a center
      // document tab via the shared `onOpenEntity -> openDocument` path.
      // Gated on `!paused`-equivalent (`landedLive`) -- a paused feed's
      // whole point is to freeze what's visible; auto-opening documents
      // out of the buffered backlog would defeat that.
      // FollowMode is gated on the panel being VISIBLE (triage
      // self-verification). Hoisting ingest to the app root fixed the lost
      // entries, but it also un-gated this side effect: the only FollowMode
      // toggle lives in `FeedHeader`, inside the component `ActivityPanel`
      // unmounts on collapse, while `feedStore.followMode` survives that
      // unmount. Without this guard, collapsing the panel with Follow left
      // on meant background file writes kept stealing the active center tab
      // (`placeCenterDocument` activates what it opens) with no feed on
      // screen to explain it and the off-switch not rendered. Ingest still
      // runs -- entries and branch dividers keep accumulating, which is the
      // whole point of the W-1 fix; only the auto-open pauses, restoring
      // the pre-D:17 behaviour where collapse implicitly stopped it.
      const followModeVisible =
        useFeedStore.getState().followMode && useWorkbenchStore.getState().activityExpanded
      if (landedLive && followModeVisible && entry.entityRef) {
        const chipRef = toChipEntityRef(entry.entityRef)
        // Ambient, not a gesture (D:17 triage, QC W-7): a background file
        // write must never evict the user from the universe they are
        // working in. Cross-universe targets are SKIPPED here; Pinned
        // Decision 1's auto-switch governs a cross-universe PRESS, which
        // this is not. See `runWithoutUniverseSwitch` for the full
        // rationale, including why backgrounding the open is not an option.
        if (chipRef) runWithoutUniverseSwitch(() => openEntity(chipRef))
      }
    }

    function handleStoreReloaded(payload: StoreReloadedPayload): void {
      // Only an ACTUAL branch switch draws a divider. A same-branch reload
      // (routine `generation` bump) fires store:reloaded for cache coherence
      // but is not a feed boundary -- its own activity entries carry the news,
      // and a full-width divider on every write would be pure noise (D:14).
      if (!payload?.branchChanged) return
      useFeedStore.getState().pushItem(createFeedDividerItem())
    }

    const unlistenEntry = window.cfab.events.on('activity:entry', handleActivityEntry)
    const unlistenReload = window.cfab.events.on('store:reloaded', handleStoreReloaded)
    return () => {
      unlistenEntry()
      unlistenReload()
    }
  }, [])
}
