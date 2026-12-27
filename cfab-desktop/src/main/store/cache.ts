/**
 * A cache for parsed store entities. Nothing is stored in it yet: every read goes to disk. Entries clear only on
 * invalidation, never by time, so do not add a TTL.
 */
export class StoreCache {
  private readonly entries = new Map<string, unknown>()

  get<T>(key: string): T | undefined {
    return this.entries.get(key) as T | undefined
  }

  set<T>(key: string, value: T): void {
    this.entries.set(key, value)
  }

  invalidate(key: string): void {
    this.entries.delete(key)
  }

  invalidateAll(): void {
    this.entries.clear()
  }
}
