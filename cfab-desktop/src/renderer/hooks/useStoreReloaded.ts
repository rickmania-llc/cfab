// Invalidates every query on `store:reloaded` (a branch switch or a manual refresh). Mount once, at the app root.
// The client is read when the effect runs, so one plugged in later is not reached.

import { useEffect } from 'react'
import { getQueryInvalidationClient } from './queryInvalidationClient'

export function useStoreReloaded(): void {
  useEffect(() => {
    const client = getQueryInvalidationClient()
    return window.cfab.events.on('store:reloaded', () => {
      client.invalidateQueries()
    })
  }, [])
}
