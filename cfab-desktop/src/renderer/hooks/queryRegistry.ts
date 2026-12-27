// Each `use*Query` hook registers its refetch under its query key, and an invalidation runs those it matches.
// All domains share this one registry because the invalidation seam holds a single client: a second registry would
// replace the first and silence its refetches.
import {
  configureQueryInvalidationClient,
  type QueryInvalidationClient,
  type QueryInvalidationFilter,
  type QueryKeyLike
} from './queryInvalidationClient'

interface RegisteredQuery {
  queryKey: QueryKeyLike
  refetch: () => void
}

const registered = new Map<symbol, RegisteredQuery>()

function keyStartsWith(key: QueryKeyLike, prefix: QueryKeyLike): boolean {
  if (prefix.length > key.length) return false
  return prefix.every((segment, index) => key[index] === segment)
}

class RendererQueryRegistryClient implements QueryInvalidationClient {
  invalidateQueries(filter?: QueryInvalidationFilter): void {
    for (const entry of registered.values()) {
      if (!filter) {
        entry.refetch()
      } else if ('queryKey' in filter) {
        if (keyStartsWith(entry.queryKey, filter.queryKey)) entry.refetch()
      } else if (filter.predicate({ queryKey: entry.queryKey })) {
        entry.refetch()
      }
    }
  }
}

let installed = false

/** Only the first call swaps in the registry, so every hook may call it. */
export function ensureQueryRegistryInstalled(): void {
  if (installed) return
  installed = true
  configureQueryInvalidationClient(new RendererQueryRegistryClient())
}

/** Registers `refetch` under `queryKey`; returns the deregistration callback (call from a `useEffect` cleanup). */
export function registerQuery(queryKey: QueryKeyLike, refetch: () => void): () => void {
  ensureQueryRegistryInstalled()
  const token = Symbol('renderer-query')
  registered.set(token, { queryKey, refetch })
  return () => {
    registered.delete(token)
  }
}
