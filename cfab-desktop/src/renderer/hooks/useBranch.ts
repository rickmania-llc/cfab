// The branch hooks over `window.cfab`. Nothing is cached: each hook reads on mount and again on `store:reloaded`.
import { useCallback, useEffect, useState } from 'react'
import type { BranchInfo } from '../../shared/types/cli'

export interface BranchQueryResult<T> {
  data: T | undefined
  isLoading: boolean
  error: Error | null
  refetch: () => void
}

export interface BranchMutationResult<Args extends unknown[]> {
  mutate: (...args: Args) => Promise<void>
  isPending: boolean
  error: Error | null
}

function toError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err))
}

/** Listens to `store:reloaded` itself, so it refetches whichever query-invalidation client is in place. */
function useBranchList(): BranchQueryResult<BranchInfo[]> {
  const [data, setData] = useState<BranchInfo[] | undefined>(undefined)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<Error | null>(null)

  const refetch = useCallback(() => {
    setIsLoading(true)
    void window.cfab.cli
      .listBranches()
      .then((branches) => {
        setData(branches)
        setError(null)
      })
      .catch((err: unknown) => {
        setError(toError(err))
      })
      .finally(() => {
        setIsLoading(false)
      })
  }, [])

  useEffect(() => {
    // Deferred a microtask so the effect never sets state synchronously.
    void Promise.resolve().then(refetch)
    return window.cfab.events.on('store:reloaded', refetch)
  }, [refetch])

  return { data, isLoading, error, refetch }
}

export function useCurrentBranch(): BranchQueryResult<BranchInfo> {
  const { data, isLoading, error, refetch } = useBranchList()
  return { data: data?.find((branch) => branch.is_active), isLoading, error, refetch }
}

export function useBranches(): BranchQueryResult<BranchInfo[]> {
  return useBranchList()
}

function useCliMutation<Args extends unknown[]>(run: (...args: Args) => Promise<void>): BranchMutationResult<Args> {
  const [isPending, setIsPending] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const mutate = useCallback(
    async (...args: Args): Promise<void> => {
      setIsPending(true)
      setError(null)
      try {
        await run(...args)
      } catch (err) {
        setError(toError(err))
        throw err
      } finally {
        setIsPending(false)
      }
    },
    [run]
  )

  return { mutate, isPending, error }
}

/** Nothing is invalidated here: main sees the branch change and emits `store:reloaded`. */
export function useSwitchBranch(): BranchMutationResult<[name: string, options?: { force?: boolean }]> {
  return useCliMutation(async (name, options) => {
    const result = await window.cfab.cli.mutate('branch switch', { name, force: options?.force })
    if (!result.ok) throw new Error(result.message ?? `branch switch to "${name}" failed`)
  })
}

export function useCreateBranch(): BranchMutationResult<[name: string, description?: string]> {
  return useCliMutation(async (name, description) => {
    const result = await window.cfab.cli.mutate('branch create', { name, description })
    if (!result.ok) throw new Error(result.message ?? `branch create "${name}" failed`)
  })
}

export function useDeleteBranch(): BranchMutationResult<[name: string]> {
  return useCliMutation(async (name) => {
    const result = await window.cfab.cli.mutate('branch delete', { name })
    if (!result.ok) throw new Error(result.message ?? `branch delete "${name}" failed`)
  })
}

export function useRenameBranch(): BranchMutationResult<[oldName: string, newName: string]> {
  return useCliMutation(async (oldName, newName) => {
    const result = await window.cfab.cli.mutate('branch rename', { oldName, newName })
    if (!result.ok) throw new Error(result.message ?? `branch rename "${oldName}" -> "${newName}" failed`)
  })
}
