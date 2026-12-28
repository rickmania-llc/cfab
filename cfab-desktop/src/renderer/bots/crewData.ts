// What Crew reads besides the list of bots.
import { useEffect, useState } from 'react'
import type { BotsPageNotes, SessionInfo } from '../../shared/ipc'
import { MEMORY_EVERY_MS } from '../../shared/sessionLimits'

/** Null until they were read for the first time. */
export function useEndedBots(): readonly SessionInfo[] | null {
  const [ended, setEnded] = useState<readonly SessionInfo[] | null>(null)
  useEffect(() => {
    let isGone = false
    let asked = 0
    const read = (): void => {
      const question = (asked += 1)
      void window.cfab.sessions.listEnded().then(
        (list) => { if (!isGone && question === asked) setEnded(list) },
        (error: unknown) => console.error('[bots] reading the ended bots failed:', error)
      )
    }
    read()
    const stop = window.cfab.events.on('sessions:changed', read)
    return () => {
      isGone = true
      stop()
    }
  }, [])
  return ended
}

/** Reads every process below the agents, so only while somebody can see the numbers. */
export function useBotMemory(isWanted: boolean): Record<string, number> {
  const [memory, setMemory] = useState<Record<string, number>>({})
  useEffect(() => {
    if (!isWanted) return
    let isGone = false
    const read = (): void => {
      if (document.visibilityState !== 'visible') return
      void window.cfab.sessions.memory().then((found) => { if (!isGone) setMemory(found) }, () => {})
    }
    read()
    const interval = setInterval(read, MEMORY_EVERY_MS)
    return () => {
      isGone = true
      clearInterval(interval)
    }
  }, [isWanted])
  return memory
}

/** No watch tells of what these depend on, so they are read when the page opens and when its window gets the focus. */
export function usePageNotes(): BotsPageNotes {
  const [notes, setNotes] = useState<BotsPageNotes>({ top: null, bottom: null })
  useEffect(() => {
    let isGone = false
    const read = (): void => {
      void window.cfab.sessions.pageNotes().then((found) => { if (!isGone) setNotes(found) }, () => {})
    }
    read()
    window.addEventListener('focus', read)
    const stop = window.cfab.events.on('system:changed', read)
    return () => {
      isGone = true
      window.removeEventListener('focus', read)
      stop()
    }
  }, [])
  return notes
}
