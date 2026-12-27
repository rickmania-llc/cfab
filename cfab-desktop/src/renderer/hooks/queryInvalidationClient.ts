// The seam `useTopic` and `useStoreReloaded` invalidate through. It has the shape of a query-cache library's
// `invalidateQueries`; `queryRegistry.ts` plugs in the client the app's query hooks use.

export type QueryKeyLike = readonly string[]

export interface QueryKeyFilter {
  queryKey: QueryKeyLike
}

export interface QueryPredicateFilter {
  predicate: (query: { queryKey: readonly unknown[] }) => boolean
}

export type QueryInvalidationFilter = QueryKeyFilter | QueryPredicateFilter

export interface QueryInvalidationClient {
  /** With no filter, everything is invalidated. */
  invalidateQueries(filter?: QueryInvalidationFilter): void
}

/** The default until another client is plugged in: it only records the calls. */
export class NoopQueryInvalidationClient implements QueryInvalidationClient {
  readonly history: QueryInvalidationFilter[] = []

  invalidateQueries(filter?: QueryInvalidationFilter): void {
    this.history.push(filter ?? { queryKey: [] })
  }
}

let activeClient: QueryInvalidationClient = new NoopQueryInvalidationClient()

/** Replaces the default client. Subscribers read the client when they start, so earlier ones keep the old one. */
export function configureQueryInvalidationClient(client: QueryInvalidationClient): void {
  activeClient = client
}

export function getQueryInvalidationClient(): QueryInvalidationClient {
  return activeClient
}
