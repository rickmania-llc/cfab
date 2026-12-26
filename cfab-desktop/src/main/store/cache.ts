/**
 * Optional parsed-entity cache with a **watcher-driven invalidation hook
 * only** (RD R6; handoff §3.2, locked D3/D4). No TTL, `staleTime`, or poll
 * anywhere -- a cache entry clears only when `invalidate(key)` is called
 * for that entity/topic, or `invalidateAll()` discards everything (the
 * `store:reloaded` clean-reload case).
 *
 * D:4 (the WatcherService) does not exist yet, so nothing wires an
 * `invalidate`/`invalidateAll` call today -- `StoreReader` ships the R6
 * interim as **no-cache (read-through)**: every read goes straight to the
 * loaders, never through `get`/`set` here. This class exists so the
 * invalidation hook D:4 will call is already a clean, stable, exercised
 * seam rather than something bolted on later. Do **not** add a TTL "to be
 * safe" in the meantime -- that would silently violate R6's contract.
 */
export class StoreCache {
  private readonly entries = new Map<string, unknown>()

  get<T>(key: string): T | undefined {
    return this.entries.get(key) as T | undefined
  }

  set<T>(key: string, value: T): void {
    this.entries.set(key, value)
  }

  /** Invalidates one cached entity/topic (the per-event hook D:4 wires into). */
  invalidate(key: string): void {
    this.entries.delete(key)
  }

  /** Discards the entire cache -- the `store:reloaded` clean-reload case. */
  invalidateAll(): void {
    this.entries.clear()
  }
}
