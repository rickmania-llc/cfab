// What the page of a backlog holds while the app runs, by project: it outlives a change of the tab, but no restart.
import { create } from 'zustand'
import type { OnTheWay, RowChange } from '../../shared/backlog/backlogRows'

export interface HeldBacklog {
  words: string
  /** The marked items, also those that the filter hides. */
  marks: readonly string[]
  onTheWay: OnTheWay
  /** The last result, for the screen reader. */
  said: string
}

const NOTHING: HeldBacklog = { words: '', marks: [], onTheWay: {}, said: '' }

const useBacklogStore = create<Record<string, HeldBacklog>>(() => ({}))

export function useHeldBacklog(project: string): HeldBacklog {
  return useBacklogStore((state) => state[project] ?? NOTHING)
}

export function heldBacklog(project: string): HeldBacklog {
  return useBacklogStore.getState()[project] ?? NOTHING
}

export function holdBacklog(project: string, change: Partial<HeldBacklog>): void {
  useBacklogStore.setState((state) => ({ [project]: { ...(state[project] ?? NOTHING), ...change } }))
}

export function showOnTheWay(project: string, item: string, before: string | null, change: RowChange | null): void {
  const { [item]: known, ...others } = heldBacklog(project).onTheWay
  holdBacklog(project, { onTheWay: change ? { ...others, [item]: { change: { ...known?.change, ...change }, before } } : others })
}
