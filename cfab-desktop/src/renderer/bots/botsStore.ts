// The one list of bots and shells that every component of a window reads.
import { useState } from 'react'
import { create } from 'zustand'
import { useShallow } from 'zustand/react/shallow'
import type { SessionInfo } from '../../shared/ipc'
import { byPlace, countBots, type BotCounts } from '../../shared/bots/crew'

interface BotsState {
  sessions: readonly SessionInfo[]
  isLoading: boolean
  /** The list could not be read; what is shown is the last one that could. */
  failed: boolean
}

export const useBotsStore = create<BotsState>(() => ({ sessions: [], isLoading: true, failed: false }))

/** Keeps the object of each session that did not change, so that a selector draws only what did. */
function withKnownObjects(list: SessionInfo[], before: readonly SessionInfo[]): readonly SessionInfo[] {
  const known = new Map(before.map((session) => [session.id, session]))
  const next = list.map((session) => {
    const old = known.get(session.id)
    return old && JSON.stringify(old) === JSON.stringify(session) ? old : session
  })
  return next.length === before.length && next.every((session, index) => session === before[index]) ? before : next
}

let asked = 0

/** An answer that a newer question has overtaken is dropped. */
export async function refreshBots(): Promise<void> {
  const question = (asked += 1)
  try {
    const list = await window.cfab.sessions.list()
    if (question !== asked) return
    const { sessions } = useBotsStore.getState()
    useBotsStore.setState({ sessions: withKnownObjects(list.sort(byPlace), sessions), isLoading: false, failed: false })
  } catch {
    if (question === asked) useBotsStore.setState({ isLoading: false, failed: true })
  }
}

for (const channel of ['sessions:changed', 'session:state', 'session:removed', 'session:launch-state'] as const) {
  window.cfab.events.on(channel, () => void refreshBots())
}
void refreshBots()

/** Everything in the list, in the order of the strip. */
export function useSessions(): readonly SessionInfo[] {
  return useBotsStore((state) => state.sessions)
}

export function useSession(id: string | null): SessionInfo | undefined {
  return useBotsStore((state) => state.sessions.find((session) => session.id === id))
}

/** As `useSession`, but a session that has left the list stays as it was, only ended: its last picture is still shown. */
export function useOpenSession(id: string | null): SessionInfo | undefined {
  const session = useSession(id)
  const [last, setLast] = useState(session)
  if (session && session !== last) setLast(session)
  return session ?? (last && last.id === id ? { ...last, look: 'ended', need: null } : undefined)
}

/** Another key when a bot runs again after its end: the old view shows its last picture and joins nothing any more. */
export function useViewKey(id: string | null, session: SessionInfo | undefined): string {
  const isOver = session?.look === 'ended' || session?.look === 'stopped'
  const [seen, setSeen] = useState({ isOver, runs: 0 })
  if (isOver !== seen.isOver) setSeen({ isOver, runs: seen.runs + (isOver ? 0 : 1) })
  return `${id}:${seen.runs}`
}

/** The sessions that *isWanted* picks; the same list as long as none of them changed. */
export function useSessionsWhere(isWanted: (session: SessionInfo) => boolean): readonly SessionInfo[] {
  return useBotsStore(useShallow((state) => state.sessions.filter(isWanted)))
}

/** Null while the list could not be read. */
export function useBotCounts(): BotCounts | null {
  return useBotsStore(useShallow((state) => (state.failed || state.isLoading ? null : countBots(state.sessions))))
}
