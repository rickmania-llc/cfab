// The renderer-wide query-invalidation registry (originally authored under
// `knowledge/queryRegistry.ts` for RD d10-knowledge-panels R6; PROMOTED here
// when d11-planning-panels R7 needed the exact same mechanism -- mirrors the
// `openDocument.ts` promotion precedent (`workbench/openDocument.ts`'s own
// header comment): a mechanism first written for one domain that a SECOND
// domain needs verbatim gets promoted to a shared home rather than
// duplicated. Duplicating this file per-domain would be a genuine bug, not
// just churn -- `configureQueryInvalidationClient` (`queryInvalidationClient.ts`)
// holds exactly ONE active client at a time; two independent registries (each
// with their own module-scoped `installed` flag and `registered` map) would
// race to install themselves as that one slot, silently orphaning whichever
// domain's registry lost the race (its already-registered refetches would
// never fire again). One shared registry -- one `registered` map, one
// installed client -- serving every domain (knowledge, planning, and any
// later D:12-D:15 panel feature) closes that hole by construction.
//
// D:4's `queryInvalidationClient.ts` ships only a `NoopQueryInvalidationClient`
// (records `invalidateQueries` calls, refetches nothing) because "no panel
// FRD exists yet to bring a real query-cache library" (that module's own
// doc comment). Rather than take on a new dependency (no
// `@tanstack/react-query` in this scaffold's `package.json`), this is a
// minimal pub-sub registry: each domain's `use*Query` hook registers its own
// refetch callback keyed by its frozen queryKey (each domain's own binding
// table) on mount and deregisters on unmount; `useTopic`'s
// `createTopicSubscription` (D:4) and `useStoreReloaded` (the global
// `store:reloaded` reset) both call `invalidateQueries` on the SAME
// `QueryInvalidationClient` seam -- installing this registry as that seam's
// active client is what turns their invalidations into real refetches.
//
// Matching semantics to a real query-cache client (D:4's own design intent):
// a `{queryKey}` filter matches every registered entry whose OWN key starts
// with that queryKey (a true prefix match -- each domain's binding-table
// targets are already the full parametrized key, e.g. `prefix('project',
// projectId)` / `prefix('epic', slug)`, so this is an exact match in
// practice); a `{predicate}` filter matches via the predicate directly; no
// filter at all (the `store:reloaded` blanket case) refetches everything.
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

/** Idempotent -- safe to call from every hook instance's mount effect, in any domain; only the first call actually swaps D:4's default no-op client. */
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
