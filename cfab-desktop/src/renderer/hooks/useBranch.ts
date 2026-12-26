// The re-backed frozen branch hooks (RD d7-workbench-shell R8; ui-port
// Branch -> D:7 hook table; ui-port-inventory grail). Re-implements
// `cfab-ui/frontend/src/hooks/useBranch.ts`'s exported hook NAMES and
// conceptual `queryKey`s verbatim -- REFERENCE ONLY, never imported --
// swapping the transport body (axios -> `window.cfab.cli.*`) and
// replacing the retired app's blanket `queryClient.invalidateQueries()`
// with the `store:reloaded` clean-reload (ui-port severance item 8).
//
// No query-cache library is wired into cfab-desktop yet (D:10-D:15 own
// that architectural choice, per `layoutPersistence.ts`'s own
// `queryInvalidationClient.ts` precedent) -- each hook below owns a small
// local fetch-on-mount + refetch-on-`store:reloaded` subscription instead
// of a shared cache entry. The conceptual `queryKey` from the frozen
// surface is documented on each hook (never a real cache key here, since
// there is no cache), so a later port to a real query-cache library is a
// drop-in, not a redesign.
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

/**
 * The shared fetch-all-branches core both `useCurrentBranch` (queryKey
 * `['branch','current']`) and `useBranches` (queryKey `['branches']`)
 * re-back onto -- both are the SAME `cli.listBranches()` call per the
 * frozen hook table, differing only in which slice of the result each
 * hook returns. Refetches on every `store:reloaded` (the workbench-wide
 * clean reload this feature's `useStoreReloaded` -- D:4 -- already
 * subscribes to at the app root; this hook adds its OWN direct
 * subscription so it refetches even if a consumer never mounts anything
 * that reads the generic query-invalidation client).
 */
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
    // Deferred to a microtask so `refetch`'s setState calls never run
    // synchronously within this effect's own commit-phase execution
    // (react-hooks/set-state-in-effect) -- a nested callback boundary, not
    // a behavior change (still effectively "fetch on mount").
    void Promise.resolve().then(refetch)
    return window.cfab.events.on('store:reloaded', refetch)
  }, [refetch])

  return { data, isLoading, error, refetch }
}

/** `['branch','current']` -> `cli.listBranches()`, the active entry. */
export function useCurrentBranch(): BranchQueryResult<BranchInfo> {
  const { data, isLoading, error, refetch } = useBranchList()
  return { data: data?.find((branch) => branch.is_active), isLoading, error, refetch }
}

/** `['branches']` -> `cli.listBranches()`, the full list. */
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

/**
 * `[MUT]` -> `cli.mutate('branch switch', {name, force})`. On success,
 * main's D:4 `BranchWatcher` detects the manifest flip and emits
 * `store:reloaded` -- THIS hook does not invalidate anything itself
 * (ui-port severance item 8: the blanket `queryClient.invalidateQueries()`
 * is replaced by that one clean-reload event, not re-derived per-hook).
 * `isPending` drives the BranchIndicator's spinner (component-catalog 2.4),
 * re-backing the ported `branchStore.switching` flag's role with local
 * hook state instead of a separate client-state store.
 */
export function useSwitchBranch(): BranchMutationResult<[name: string, options?: { force?: boolean }]> {
  return useCliMutation(async (name, options) => {
    const result = await window.cfab.cli.mutate('branch switch', { name, force: options?.force })
    if (!result.ok) throw new Error(result.message ?? `branch switch to "${name}" failed`)
  })
}

/** `[MUT]` -> `cli.mutate('branch create', {name, description, empty})`. Behind the branch picker (v1 minimum is switch, per the RD). */
export function useCreateBranch(): BranchMutationResult<[name: string, description?: string]> {
  return useCliMutation(async (name, description) => {
    const result = await window.cfab.cli.mutate('branch create', { name, description })
    if (!result.ok) throw new Error(result.message ?? `branch create "${name}" failed`)
  })
}

/** `[MUT]` -> `cli.mutate('branch delete', {name})`. Behind the branch picker. */
export function useDeleteBranch(): BranchMutationResult<[name: string]> {
  return useCliMutation(async (name) => {
    const result = await window.cfab.cli.mutate('branch delete', { name })
    if (!result.ok) throw new Error(result.message ?? `branch delete "${name}" failed`)
  })
}

/** `[MUT]` -> `cli.mutate('branch rename', {oldName, newName})`. Behind the branch picker. */
export function useRenameBranch(): BranchMutationResult<[oldName: string, newName: string]> {
  return useCliMutation(async (oldName, newName) => {
    const result = await window.cfab.cli.mutate('branch rename', { oldName, newName })
    if (!result.ok) throw new Error(result.message ?? `branch rename "${oldName}" -> "${newName}" failed`)
  })
}
