// The way of the pages to the bots on their work. A selector gives the same list while no bot in it changed.
import { useShallow } from 'zustand/react/shallow'
import type { SessionInfo } from '../../shared/ipc'
import { botsInRow, botsOn, isBeingUpdated, whyNoDelete, type Work } from '../../shared/bots/botWork'
import { useBotsStore } from '../bots/botsStore'

export function useBotsOn(work: Work): readonly SessionInfo[] {
  return useBotsStore(useShallow((state) => botsOn(state.sessions, work)))
}

export function useBotsInRow(epic: string, isOpen: boolean): readonly SessionInfo[] {
  return useBotsStore(useShallow((state) => botsInRow(state.sessions, epic, isOpen)))
}

export function useWhyNoDelete(epic: string): string | null {
  return useBotsStore((state) => whyNoDelete(state.sessions, epic))
}

export function useIsBeingUpdated(project: string): boolean {
  return useBotsStore((state) => isBeingUpdated(state.sessions, project))
}

/** Built once per session list, so sorting does not filter the sessions again for every epic. */
export function runningCountByEpic(sessions: readonly SessionInfo[]): Map<string, number> {
  const counts = new Map<string, number>()
  for (const { state, epicSlug } of sessions) {
    if (state !== 'exited' && epicSlug) counts.set(epicSlug, (counts.get(epicSlug) ?? 0) + 1)
  }
  return counts
}
