// What Crew reads besides the list of bots.
import { useCallback, useEffect, useState } from 'react'
import type { BotsPageNotes, RunToReview, SessionInfo } from '../../shared/ipc'
import { INDEX_SHOWN_EVERY_MS, MEMORY_EVERY_MS } from '../../shared/sessionLimits'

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

/** No watch tells of the records' state, so these are read when the page opens and when its window gets the focus as well. */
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

export function useRunsToReview(): readonly RunToReview[] {
  const [reviews, setReviews] = useState<readonly RunToReview[]>([])
  useEffect(() => {
    let isGone = false
    let asked = 0
    const read = (): void => {
      const question = (asked += 1)
      void window.cfab.bots.runsToReview().then(
        (found) => { if (!isGone && question === asked) setReviews((before) => (JSON.stringify(before) === JSON.stringify(found) ? before : found)) },
        (error: unknown) => console.error('[bots] reading the runs to review failed:', error)
      )
    }
    read()
    const stop = window.cfab.events.on('sessions:changed', read)
    return () => {
      isGone = true
      stop()
    }
  }, [])
  return reviews
}

const takePicture = (): void => void window.cfab.bots.clearSince().catch((error: unknown) => console.error('[bots] keeping how Crew was failed:', error))
let leaving: ReturnType<typeof setTimeout> | undefined

/** What is new when Crew comes to the front. How it is then is kept once the user leaves. */
export function useSinceLast(isShown: boolean): { line: string | null; clear: () => void } {
  const [line, setLine] = useState<string | null>(null)
  useEffect(() => {
    if (!isShown) return
    // It was not left: React only put the page together again.
    clearTimeout(leaving)
    let isGone = false
    void window.cfab.bots.sinceLast().then((found) => { if (!isGone) setLine(found) }, (error: unknown) => console.error('[bots] reading what is new failed:', error))
    window.addEventListener('pagehide', takePicture)
    return () => {
      isGone = true
      window.removeEventListener('pagehide', takePicture)
      setLine(null)
      leaving = setTimeout(takePicture, 0)
    }
  }, [isShown])
  const clear = useCallback(() => {
    setLine(null)
    takePicture()
  }, [])
  return { line, clear }
}

/** Says that the count of an index bot is on the screen, without which nobody counts. */
export function useIndexShown({ id, job, look }: Pick<SessionInfo, 'id' | 'job' | 'look'>): void {
  const isIndexing = job === 'index' && look === 'working'
  useEffect(() => {
    if (!isIndexing) return
    const say = (): void => {
      if (document.visibilityState === 'visible') void window.cfab.sessions.indexShown(id).catch(() => {})
    }
    say()
    const interval = setInterval(say, INDEX_SHOWN_EVERY_MS)
    return () => clearInterval(interval)
  }, [id, isIndexing])
}
