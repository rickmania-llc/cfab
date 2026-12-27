import { useEffect, useRef } from 'react'
import { createTopicSubscription } from './topicSubscription'
import type { QueryKey } from '../../shared/topicBindings'

export interface UseTopicOptions {
  /** Also invalidated on every event. A `file:{path}` topic has no other way to know its query keys. */
  queryKeys?: readonly QueryKey[]
  /** The CLI-resolved source root: required for a `source:{projectId}` topic, ignored otherwise. */
  root?: string
  /** False skips subscribing, e.g. until the root or id is known. Defaults to true. */
  enabled?: boolean
  /** Keeps a run-topic subscription alive after the run turns terminal, for as long as the panel is mounted. */
  holdAfterTerminal?: boolean
}

/** A coarse topic also hears writes beneath it, as the watcher fires every ancestor topic. */
export function useTopic(topic: string, options?: UseTopicOptions): void {
  // Kept in a ref so that a new `options` object does not resubscribe.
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
