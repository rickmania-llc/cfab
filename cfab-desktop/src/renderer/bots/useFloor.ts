import { useEffect, useState } from 'react'
import { keepUnchanged, type FloorData } from '../../shared/bots/columns'
import { paced, type PaceClock } from '../../shared/paced'
import { FLOOR_EVERY_MS } from '../../shared/sessionLimits'
import { createTopicSubscription } from '../hooks/topicSubscription'

const CLOCK: PaceClock = {
  now: () => Date.now(),
  after: (ms, act) => {
    const timer = setTimeout(act, ms)
    return () => clearTimeout(timer)
  }
}

/** Null until it was read. While nobody sees the page, nothing is read. */
export function useFloor(isShown: boolean): FloorData | null {
  const [floor, setFloor] = useState<FloorData | null>(null)
  useEffect(() => {
    if (!isShown) return
    let isGone = false
    let asked = 0
    const pace = paced(() => {
      const question = (asked += 1)
      void window.cfab.store.getFloor().then(
        (found) => { if (!isGone && question === asked) setFloor((before) => keepUnchanged(before, found)) },
        (error: unknown) => console.error('[bots] reading the Floor failed:', error)
      )
    }, FLOOR_EVERY_MS, CLOCK)
    const client = { invalidateQueries: pace.ask }
    const topics = ['planning/*', 'factory/runs/*'].map((topic) => createTopicSubscription(topic, window.cfab.watch, window.cfab.events, {}, client))
    const stop = window.cfab.events.on('store:reloaded', pace.ask)
    pace.ask()
    return () => {
      isGone = true
      pace.stop()
      stop()
      for (const topic of topics) topic.dispose()
    }
  }, [isShown])
  return floor
}
