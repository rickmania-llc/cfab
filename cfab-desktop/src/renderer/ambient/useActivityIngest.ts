// The activity feed's subscriptions live at the app root, not in the feed: collapsing the activity panel unmounts it,
// and the main process does not replay `activity:entry`, so entries sent meanwhile would be lost.
import { useEffect } from 'react'
import type { ActivityEntry } from '../../shared/types/topics'
import type { StoreReloadedPayload } from '../../shared/ipc'
import { openEntity } from '../workbench/openEntity'
import { runWithoutUniverseSwitch } from '../workbench/openDocument'
import { useWorkbenchStore } from '../workbench/workbenchStore'
import { toChipEntityRef } from './entityRefAdapter'
import { createFeedDividerItem, createFeedEntryItem, useFeedStore } from './feedStore'

/** Feeds `feedStore` for the life of the app. Mount it exactly once. */
export function useActivityIngest(): void {
  useEffect(() => {
    function handleActivityEntry(entry: ActivityEntry): void {
      const item = createFeedEntryItem(entry)
      const landedLive = useFeedStore.getState().pushItem(item)
      // Follow mode opens the entry's document, but not while the feed is paused, nor while the panel is collapsed:
      // its off switch is then hidden, and background writes would keep taking over the center tab.
      const followModeVisible =
        useFeedStore.getState().followMode && useWorkbenchStore.getState().activityExpanded
      if (landedLive && followModeVisible && entry.entityRef) {
        const chipRef = toChipEntityRef(entry.entityRef)
        // A background write must not move the user to another universe, so a target in another one is skipped.
        if (chipRef) runWithoutUniverseSwitch(() => openEntity(chipRef))
      }
    }

    function handleStoreReloaded(payload: StoreReloadedPayload): void {
      // A reload on the same branch is routine and draws no divider.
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
