// Git reads for the Code section. Every query is keyed under ['git', projectId, ...], so the `git:{projectId}`
// topic (HEAD, index and branch ref changes) refreshes all of them at once.
import { useEffect, useRef } from 'react'
import { useFactoryQuery } from '../../factory/useFactory'
import { registerQuery } from '../../hooks/queryRegistry'
import { useTopic } from '../../hooks/useTopic'
import type { QueryKey } from '../../../shared/topicBindings'
import type { GitChangeList, GitRepoInfo } from '../../../shared/types/git'
import type { GitViewMode } from '../gitViewStore'

const STATUS_POLL_MS = 5000
/** A slow status call stretches the poll to this many times its own duration. */
const STATUS_BACKOFF_FACTOR = 5

export interface GitQueryResult<T> {
  data: T | undefined
  isLoading: boolean
  refetch: () => void
}

// Results are tagged with the key they were fetched for, so a project or mode switch never shows the previous answer.
export function useGitQuery<T>(queryKey: QueryKey, fetcher: () => Promise<T>, enabled: boolean): GitQueryResult<T> {
  const signature = queryKey.join('\0')
  const result = useFactoryQuery(queryKey, async () => ({ signature, value: await fetcher() }), { enabled })
  const data = enabled && result.data?.signature === signature ? result.data.value : undefined
  return { data, isLoading: result.isLoading, refetch: result.refetch }
}

// Holds the `git:` topic subscription that keeps every other git query for this project live.
export function useGitRepo(projectId: string | undefined, root: string | undefined): GitQueryResult<GitRepoInfo> {
  const enabled = Boolean(projectId && root)
  useTopic(enabled ? `git:${projectId}` : '', { enabled, root })
  return useGitQuery(['git', projectId ?? '', 'repo', root ?? ''], () => window.cfab.git.repoInfo(root ?? ''), enabled)
}

function changesKey(projectId: string, root: string, mode: GitViewMode): QueryKey {
  if (mode.kind === 'compare') return ['git', projectId, 'changes', root, 'compare', mode.base, mode.head]
  return ['git', projectId, 'changes', root, mode.kind]
}

// Deep edits never reach the shallow source watch, so the working tree is polled while the window has focus.
export function useGitChanges(
  projectId: string | undefined,
  root: string | undefined,
  mode: GitViewMode,
  enabled: boolean
): GitQueryResult<GitChangeList> {
  const active = Boolean(enabled && projectId && root && mode.kind !== 'browse')
  const lastDurationRef = useRef(0)
  const query = useGitQuery(
    changesKey(projectId ?? '', root ?? '', mode),
    async () => {
      const startedAt = performance.now()
      const result =
        mode.kind === 'compare'
          ? await window.cfab.git.compare(root ?? '', mode.base, mode.head)
          : await window.cfab.git.status(root ?? '')
      lastDurationRef.current = performance.now() - startedAt
      return result
    },
    active
  )
  const { refetch } = query
  const polling = active && mode.kind === 'worktree'

  useEffect(() => {
    if (!polling || !projectId) return undefined
    return registerQuery(['source-tree', projectId, 'git-status'], refetch)
  }, [polling, projectId, refetch])

  useEffect(() => {
    if (!polling) return undefined
    let timer: ReturnType<typeof setTimeout>
    const schedule = (): void => {
      timer = setTimeout(tick, Math.max(STATUS_POLL_MS, lastDurationRef.current * STATUS_BACKOFF_FACTOR))
    }
    const tick = (): void => {
      if (document.visibilityState === 'visible' && document.hasFocus()) refetch()
      schedule()
    }
    schedule()
    window.addEventListener('focus', refetch)
    return () => {
      clearTimeout(timer)
      window.removeEventListener('focus', refetch)
    }
  }, [polling, refetch])

  return query
}
