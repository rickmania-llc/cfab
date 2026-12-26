// Wires the global `store:reloaded` broadcast (RD d4-watcher-topics R3's
// branch-switch clean reload, and R8's manual-refresh affordance) to a
// blanket invalidation of every query -- the one global reset, distinct
// from `useTopic`'s per-key invalidation (R5's own "Affects" note: "a small
// module wiring store:reloaded to a blanket queryClient reset"). Mount this
// once, near the app root -- unlike `useTopic`, there is exactly one of
// these for the whole renderer, not one per panel.

import { useEffect } from 'react'
import { getQueryInvalidationClient } from './queryInvalidationClient'

export function useStoreReloaded(): void {
  useEffect(() => {
    const client = getQueryInvalidationClient()
    return window.cfab.events.on('store:reloaded', () => {
      // No filter -- reset everything (mirrors the retired web app's
      // `useSwitchBranch` "invalidate ALL queries" behavior, now delivered
      // as one event instead of a poll-driven blanket call, RD R3 severance
      // item 8).
      client.invalidateQueries()
    })
  }, [])
}
