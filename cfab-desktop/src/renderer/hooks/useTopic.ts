// The generic renderer subscription hook (RD d4-watcher-topics R5) --
// replaces the web app's TanStack `staleTime`/polling/SSE/WebSocket
// invalidation with a single watcher-driven source. A thin React wrapper
// over `topicSubscription.ts`'s framework-free subscribe/invalidate/dispose
// core: subscribes on mount, unsubscribes on unmount, safe under StrictMode's
// mount/cleanup/remount double-invoke (dispose() is idempotent and a
// still-in-flight subscribe() is torn down the instant it resolves).

import { useEffect, useRef } from 'react'
import { createTopicSubscription } from './topicSubscription'
import type { QueryKey } from '../../shared/topicBindings'

export interface UseTopicOptions {
  /**
   * Extra queryKeys to invalidate on every coalesced event for this topic,
   * beyond whatever the binding table (R6) resolves automatically. Required
   * for a `file:{path}` topic (only the panel that opened the file knows
   * which frozen queryKey it corresponds to) and available for
   * `source:{projectId}` if a panel wants its own queryKey name instead of
   * the table's placeholder (R6: "the queryKey name is D13's to finalize").
   */
  queryKeys?: readonly QueryKey[]
  /** The CLI-resolved source root -- required for a `source:{projectId}` topic (R1/R4); ignored otherwise. */
  root?: string
  /** Skip subscribing entirely (e.g. the panel hasn't resolved its root/id yet). Defaults to `true`. */
  enabled?: boolean
  /** Keeps a run-topic subscription alive after the run turns terminal, for as long as the panel is mounted. */
  holdAfterTerminal?: boolean
}

/**
 * Subscribes to `topic` and invalidates its bound queryKey(s) on every
 * coalesced event. The hook honors the hierarchical topic model (R1)
 * implicitly: WatcherService already fires an event on every ancestor topic
 * a write bubbles to (R1/R4's fan-out), so a hook subscribed to a coarser
 * topic (e.g. `planning/checkout-v2`) receives its own `topic:` event
 * whenever anything beneath it changes -- this hook never needs to walk
 * ancestors itself, only resolve the exact topic it was called with.
 */
export function useTopic(topic: string, options?: UseTopicOptions): void {
  // Read on every render without re-subscribing on every render -- only the
  // primitive fields below (topic/enabled/root) should trigger a
  // resubscribe; an unstable `options` object identity must not.
  //
  // R-J1 (d16-desktop-punch-list): the ref write moves into its own
  // no-dependency-array `useEffect` (runs after EVERY render, same
  // "always holds the latest `options`" guarantee as the old
  // during-render write) -- satisfies `react-hooks/refs` ("cannot update
  // a ref during render"). `getExtraQueryKeys` below only ever reads this
  // ref from an async callback well after render+effects settle (a later
  // coalesced watcher event), so effect-timing (vs. render-timing) is
  // never observable to it.
  const optionsRef = useRef(options)
  useEffect(() => {
    optionsRef.current = options
  })

  const enabled = options?.enabled ?? true
  const root = options?.root
  const holdAfterTerminal = options?.holdAfterTerminal === true

  useEffect(() => {
    if (!enabled || !topic) return

    const subscription = createTopicSubscription(topic, window.cfab.watch, window.cfab.events, {
      root,
      holdAfterTerminal,
      getExtraQueryKeys: () => optionsRef.current?.queryKeys
    })

    return () => subscription.dispose()
  }, [topic, enabled, root, holdAfterTerminal])
}
