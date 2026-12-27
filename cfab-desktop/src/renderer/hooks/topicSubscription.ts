// The core of `useTopic`, free of React so it can be tested without a renderer: it subscribes one topic, invalidates
// that topic's query keys on every event, and disposes once.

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
  /** The CLI-resolved source root: required for a `source:{projectId}` topic, ignored otherwise. */
  root?: string
  /** Keeps a run-topic subscription alive after the run turns terminal, until this handle is disposed. */
  holdAfterTerminal?: boolean
  /** Read again on every event, so the keys can change without a resubscribe. A `file:{path}` topic needs them. */
  getExtraQueryKeys?: () => readonly QueryKey[] | undefined
}

export interface TopicSubscriptionHandle {
  dispose: () => void
}

/** `dispose()` may run before `subscribe` resolves (StrictMode, a quick unmount): the late id is unsubscribed then. */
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
