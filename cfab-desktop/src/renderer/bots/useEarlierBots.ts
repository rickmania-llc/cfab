import { useEffect, useState } from 'react'
import type { EarlierBots as Earlier, WorkRef } from '../../shared/ipc'
import { keyOfWork } from '../../shared/bots/workChoice'
import { useBotsStore } from './botsStore'

/** Changes when a bot comes, ends or goes to other work, and not with every word that one says. */
const signature = (sessions: ReturnType<typeof useBotsStore.getState>['sessions']): string =>
  sessions.map(({ id, look, link }) => `${id} ${look === 'ended'} ${link?.epic} ${link?.feature} ${link?.roadmap} ${link?.project}`).join('\n')

/** Null until it was read. The pages up to *page* are read again together. */
export function useEarlierBots(work: WorkRef, page = 0): Earlier | null {
  const key = keyOfWork(work)
  const present = useBotsStore((state) => signature(state.sessions))
  const [read, setRead] = useState<{ key: string; earlier: Earlier } | null>(null)
  useEffect(() => {
    let isGone = false
    Promise.all(Array.from({ length: page + 1 }, (_, at) => window.cfab.sessions.earlier(work, at))).then(
      (pages) => { if (!isGone) setRead({ key, earlier: { bots: pages.flatMap(({ bots }) => bots), hasMore: pages.at(-1)?.hasMore ?? false } }) },
      (error: unknown) => console.error('[bots] reading the earlier bots failed:', error)
    )
    return () => { isGone = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, page, present])
  return read?.key === key ? read.earlier : null
}
