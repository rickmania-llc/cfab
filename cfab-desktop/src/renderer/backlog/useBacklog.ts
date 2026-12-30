// The backlog read hooks. Each asks again when a watcher topic invalidates its key (`topicBindings.ts`).
import { useCallback, useRef, useState } from 'react'
import type {
  BacklogChanges, BacklogItem, BacklogProposal, BacklogRead, BacklogRow, BacklogTrail, PastRuns, ProjectCounts, ProposalSummary, TrailOf
} from '../../shared/backlogShapes'
import { viewFrom, viewKey, viewText, type BacklogView } from '../../shared/backlog/backlogView'
import type { QueryKey } from '../../shared/topicBindings'
import { useTopic } from '../hooks/useTopic'
import { useKnowledgeQuery } from '../knowledge/hooks/useKnowledge'

export interface BacklogQuery<T> {
  /** Nothing until the first answer; the last one stays while a newer one is on its way. */
  read: BacklogRead<T> | undefined
  data: T | undefined
  isLoading: boolean
  refetch: () => void
}

function useBacklogQuery<T>(key: QueryKey, ask: () => Promise<BacklogRead<T>>, enabled = true): BacklogQuery<T> {
  const name = key.join('\0')
  const good = useRef<{ name: string; data: T } | null>(null)
  const query = useKnowledgeQuery(key, async () => {
    const read = await ask().catch((error: unknown): BacklogRead<T> => ({ state: 'error', message: error instanceof Error ? error.message : String(error) }))
    if (read.state === 'ok') good.current = { name, data: read.data }
    // What was read before stays on the page while the store cannot be read.
    const data = read.state === 'ok' || (read.state === 'error' && good.current?.name === name) ? good.current?.data : undefined
    return { name, read, data }
  }, { enabled })
  const now = query.data?.name === name ? query.data : undefined
  return { read: now?.read, data: now?.data, isLoading: query.isLoading, refetch: query.refetch }
}

/** The numbers of all projects, in one call for every card and row that shows them. */
export function useBacklogCounts(): BacklogQuery<ProjectCounts[]> {
  useTopic('backlogs/*')
  return useBacklogQuery(['backlog-counts'], () => window.cfab.backlog.counts())
}

export function useBacklogList(project: string, enabled = true): BacklogQuery<BacklogRow[]> {
  useTopic(`backlogs/${project}/*`, { enabled })
  useTopic('planning/*', { enabled })
  return useBacklogQuery(['backlog', project, 'list'], () => window.cfab.backlog.list(project), enabled)
}

export function useBacklogItem(project: string, name: string | null): BacklogQuery<BacklogItem> {
  useTopic(`backlogs/${project}/*`, { enabled: name !== null })
  return useBacklogQuery(['backlog', project, 'item', name ?? ''], () => window.cfab.backlog.item(name ?? ''), name !== null)
}

/** Not kept anywhere: it depends on the repository, which nothing here watches. */
export function useBacklogChanges(project: string, items: readonly string[]): BacklogQuery<BacklogChanges> {
  return useBacklogQuery(
    ['backlog', project, 'changes', items.join(',')], () => window.cfab.backlog.changes(project, [...items]), items.length > 0
  )
}

export function useBacklogTrail(of: TrailOf, enabled = true): BacklogQuery<BacklogTrail> {
  useTopic('backlogs/*', { enabled })
  useTopic('planning/*', { enabled })
  const key = 'run' in of ? ['backlog-trail', 'run', of.run] : ['backlog-trail', 'feature', of.epic, of.feature]
  return useBacklogQuery(key, () => window.cfab.backlog.trail(of), enabled)
}

export function useProposals(project: string, enabled = true): BacklogQuery<ProposalSummary[]> {
  useTopic(`backlogs/${project}/*`, { enabled })
  return useBacklogQuery(['backlog', project, 'proposals'], () => window.cfab.backlog.proposals(project), enabled)
}

export function useProposal(project: string, id: string | null): BacklogQuery<BacklogProposal> {
  useTopic(`backlogs/${project}/*`, { enabled: id !== null })
  return useBacklogQuery(['backlog', project, 'proposal', id ?? ''], () => window.cfab.backlog.proposal(project, id ?? ''), id !== null)
}

export function usePastRuns(project: string, enabled = true): BacklogQuery<PastRuns> {
  useTopic(`backlogs/${project}/*`, { enabled })
  return useBacklogQuery(['backlog', project, 'past-runs'], () => window.cfab.backlog.pastRuns(project), enabled)
}

function stored(project: string): BacklogView {
  try {
    return viewFrom(window.localStorage.getItem(viewKey(project)))
  } catch {
    return viewFrom(null)
  }
}

/** The filter, the sort order and the widths of a project, kept from one start of the app to the next. */
export function useBacklogView(project: string): [BacklogView, (next: BacklogView) => void] {
  const [view, setView] = useState(() => ({ project, value: stored(project) }))
  if (view.project !== project) setView({ project, value: stored(project) })
  const change = useCallback((next: BacklogView) => {
    setView({ project, value: next })
    try {
      window.localStorage.setItem(viewKey(project), viewText(next))
    } catch {
      // Without storage the choice holds until the page closes.
    }
  }, [project])
  return [view.value, change]
}
