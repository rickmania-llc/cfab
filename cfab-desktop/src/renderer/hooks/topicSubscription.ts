// The framework-free core of `useTopic` (RD d4-watcher-topics R5) --
// subscribes one topic over the `window.cfab` bridge, invalidates its
// bound queryKey(s) (+ any caller-supplied extras) on every coalesced
// event, and exposes a single idempotent `dispose()`. Extracted out of the
// React hook itself (`useTopic.ts`) so this exact subscribe/unsubscribe/
// cancelled-race logic is unit-testable without a DOM or a React renderer --
// no `react` import anywhere in this file.

import { queryKeysForTopic, type QueryKey } from '../../shared/topicBindings'
import { getQueryInvalidationClient, type QueryInvalidationClient } from './queryInvalidationClient'
import type { TopicEvent } from '../../shared/types/topics'

/** The slice of `window.cfab.watch` this module needs. */
export interface CfabWatchBridge {
  subscribe(topic: string, opts?: { root?: string; holdAfterTerminal?: boolean }): Promise<string>
  unsubscribe(subscriptionId: string): Promise<void>
}

/** The slice of `window.cfab.events` this module needs. */
export interface CfabEventsBridge {
  on(channel: `topic:${string}`, listener: (payload: TopicEvent) => void): () => void
}

export interface TopicSubscriptionOptions {
  /** The CLI-resolved source root -- required for a `source:{projectId}` topic (R1/R4); ignored otherwise. */
  root?: string
  /** Keeps a run-topic subscription alive after the run turns terminal, until this handle is disposed. */
  holdAfterTerminal?: boolean
  /**
   * Lazily re-read on every coalesced event (not captured once at
   * subscribe-time) so a caller's queryKeys can change across renders
   * without forcing a resubscribe. Required for a `file:{path}` topic (R6
   * has no generic binding-table row for a bare path).
   */
  getExtraQueryKeys?: () => readonly QueryKey[] | undefined
}

export interface TopicSubscriptionHandle {
  dispose: () => void
}

/**
 * Subscribes `topic` over `watch`/`events`. `watch.subscribe` is invoked
 * fire-and-forget; if `dispose()` is called before it resolves (an
 * immediate unmount, or React StrictMode's mount/cleanup/remount
 * double-invoke), the resolved subscriptionId is unsubscribed the instant
 * it arrives rather than leaking a server-side subscription nothing would
 * otherwise ever tear down.
 */
export function createTopicSubscription(
  topic: string,
  watch: CfabWatchBridge,
  events: CfabEventsBridge,
  options?: TopicSubscriptionOptions,
  client: QueryInvalidationClient = getQueryInvalidationClient()
): TopicSubscriptionHandle {
  let subscriptionId: string | null = null
  let disposed = false

  const invalidate = (): void => {
    for (const target of queryKeysForTopic(topic)) {
      if (target.kind === 'prefix') {
        client.invalidateQueries({ queryKey: target.queryKey })
      } else {
        client.invalidateQueries({ predicate: (query) => target.matches(query.queryKey) })
      }
    }
    for (const extra of options?.getExtraQueryKeys?.() ?? []) {
      client.invalidateQueries({ queryKey: extra })
    }
  }

  // Registered before the subscribe invoke settles -- WatcherService cannot
  // fan an event to us until after it has processed our subscribe(), so
  // there is no missed-event window either way; this ordering just avoids
  // ever depending on invoke-resolution timing.
  // R-J1 (d16-desktop-punch-list): no `(event: TopicEvent)` param -- this
  // listener never reads the payload, only reacts to "something
  // happened." A zero-arg callback still satisfies `CfabEventsBridge.
  // on`'s `(payload: TopicEvent) => void` listener type (fewer declared
  // params is a valid assignable function shape); the unused-param lint
  // error this replaces required an ACTUAL (even if renamed/`_`-prefixed)
  // parameter to trigger, so dropping it entirely is the correct fix, not
  // a rename.
  const unlisten = events.on(`topic:${topic}`, () => invalidate())

  const subscribeOptions = {
    ...(options?.root ? { root: options.root } : {}),
    ...(options?.holdAfterTerminal ? { holdAfterTerminal: true } : {})
  }
  const hasOptions = Object.keys(subscribeOptions).length > 0
  void watch.subscribe(topic, hasOptions ? subscribeOptions : undefined).then((id) => {
    if (disposed) {
      void watch.unsubscribe(id)
      return
    }
    subscriptionId = id
  })

  return {
    dispose(): void {
      if (disposed) return
      disposed = true
      unlisten()
      if (subscriptionId) {
        void watch.unsubscribe(subscriptionId)
      }
    }
  }
}
