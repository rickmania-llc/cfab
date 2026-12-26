// The injectable query-invalidation seam `useTopic`/`useStoreReloaded` drive
// (RD d4-watcher-topics R5). No panel FRD (D:10-D:15) exists yet to bring a
// real query-cache library, so this feature ships a minimal default client
// rather than taking that architectural dependency decision itself -- the
// interface shape is deliberately identical to a real query-cache client's
// own `invalidateQueries(filters?)` call (prefix-match by `queryKey`, a
// `predicate` escape hatch, or -- called with no filter -- "invalidate
// everything"), so `configureQueryInvalidationClient` is a zero-adaptation
// drop-in point once a later feature wires one up.

export type QueryKeyLike = readonly string[]

export interface QueryKeyFilter {
  queryKey: QueryKeyLike
}

export interface QueryPredicateFilter {
  predicate: (query: { queryKey: readonly unknown[] }) => boolean
}

export type QueryInvalidationFilter = QueryKeyFilter | QueryPredicateFilter

export interface QueryInvalidationClient {
  /** No filter -- reset everything (the `store:reloaded` blanket case, R3/R5). */
  invalidateQueries(filter?: QueryInvalidationFilter): void
}

/**
 * The default client: performs no real cache eviction (there is no cache
 * yet), but is genuinely observable (`history`) so this plumbing is
 * exercised/verified before any panel FRD gives it something real to do.
 */
export class NoopQueryInvalidationClient implements QueryInvalidationClient {
  readonly history: QueryInvalidationFilter[] = []

  invalidateQueries(filter?: QueryInvalidationFilter): void {
    this.history.push(filter ?? { queryKey: [] })
  }
}

let activeClient: QueryInvalidationClient = new NoopQueryInvalidationClient()

/**
 * Plugs in a real query-cache client (e.g. a TanStack Query `QueryClient`,
 * which already structurally satisfies this interface) -- call once, before
 * any `useTopic`/`useStoreReloaded` consumer mounts. D:10-D:15's own choice
 * of library, not this feature's.
 */
export function configureQueryInvalidationClient(client: QueryInvalidationClient): void {
  activeClient = client
}

export function getQueryInvalidationClient(): QueryInvalidationClient {
  return activeClient
}
