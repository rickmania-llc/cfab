import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { dirname } from 'node:path'
import type { AgentCapabilityRecord } from './AgentCapabilityService'

const MAX_SCOPES = 16
const MAX_BYTES = 524_288

interface CacheFile {
  schemaVersion: 1
  records: AgentCapabilityRecord[]
}

export class CapabilityCache {
  private readonly filePath: string
  private records: AgentCapabilityRecord[] | null = null
  private loadPromise: Promise<AgentCapabilityRecord[]> | null = null
  private persistSequence = 0
  private mutationTail: Promise<void> = Promise.resolve()

  constructor(filePath: string) {
    this.filePath = filePath
  }

  /** Records never age out; only an explicit refresh or a changed scope replaces them. */
  async get(scopeKey: string): Promise<AgentCapabilityRecord | undefined> {
    const records = await this.load()
    const index = records.findIndex((record) => record.scopeKey === scopeKey)
    if (index < 0) return undefined
    const record = records[index]
    records.splice(index, 1)
    records.push(record)
    return structuredClone(record)
  }

  /** Unlike `get` it leaves the order alone, which decides which record is dropped first. */
  async latestOf(client: AgentCapabilityRecord['client']): Promise<AgentCapabilityRecord | undefined> {
    const records = (await this.load()).filter((record) => record.client === client)
    if (records.length === 0) return undefined
    return structuredClone(records.reduce((latest, record) => record.discoveredAt > latest.discoveredAt ? record : latest))
  }

  async put(record: AgentCapabilityRecord): Promise<void> {
    return this.serialize(async () => {
      if (!isSafeRecord(record)) return
      const records = await this.load()
      const existing = records.findIndex((candidate) => candidate.scopeKey === record.scopeKey)
      if (existing >= 0) records.splice(existing, 1)
      records.push(structuredClone(record))
      while (records.length > MAX_SCOPES) records.shift()
      const body = JSON.stringify({ schemaVersion: 1, records } satisfies CacheFile)
      if (Buffer.byteLength(body, 'utf8') > MAX_BYTES) return
      await mkdir(dirname(this.filePath), { recursive: true })
      const temporary = `${this.filePath}.${this.persistSequence++}.tmp`
      await writeFile(temporary, body, 'utf8')
      await rename(temporary, this.filePath)
    })
  }

  async clearScope(scopeKey: string): Promise<void> {
    return this.serialize(async () => {
      const records = await this.load()
      this.records = records.filter((record) => record.scopeKey !== scopeKey)
    })
  }

  private serialize(operation: () => Promise<void>): Promise<void> {
    const mutation = this.mutationTail.then(operation)
    // A failed optional cache write must not poison later mutations.
    this.mutationTail = mutation.then(() => undefined, () => undefined)
    return mutation
  }

  private async load(): Promise<AgentCapabilityRecord[]> {
    if (this.records) return this.records
    this.loadPromise ??= this.loadFromDisk()
    return this.loadPromise
  }

  private async loadFromDisk(): Promise<AgentCapabilityRecord[]> {
    try {
      const raw = await readFile(this.filePath, 'utf8')
      if (Buffer.byteLength(raw, 'utf8') > MAX_BYTES) return (this.records = [])
      const parsed = JSON.parse(raw) as Partial<CacheFile>
      if (parsed.schemaVersion !== 1 || !Array.isArray(parsed.records) || parsed.records.length > MAX_SCOPES) {
        return (this.records = [])
      }
      this.records = parsed.records.filter(isSafeRecord)
      return this.records
    } catch {
      return (this.records = [])
    }
  }
}

function isSafeRecord(value: unknown): value is AgentCapabilityRecord {
  if (!value || typeof value !== 'object') return false
  const record = value as Partial<AgentCapabilityRecord>
  return (
    typeof record.scopeKey === 'string' && record.scopeKey.length <= 256 &&
    (record.client === 'claude' || record.client === 'codex' || record.client === 'agy') &&
    typeof record.capabilityRef === 'string' && record.capabilityRef.length > 0 && record.capabilityRef.length <= 256 &&
    typeof record.executablePath === 'string' && record.executablePath.length > 0 && record.executablePath.length <= 4096 &&
    typeof record.version === 'string' && record.version.length <= 64 &&
    typeof record.contextGeneration === 'string' && record.contextGeneration.length > 0 && record.contextGeneration.length <= 256 &&
    (record.source === 'claude-local-model' || record.source === 'codex-app-server' || record.source === 'agy-cli-models') &&
    record.status === 'available' &&
    typeof record.discoveredAt === 'number' && Number.isFinite(record.discoveredAt) && record.discoveredAt >= 0 &&
    (record.defaultModel === undefined || (typeof record.defaultModel === 'string' && record.defaultModel.length <= 256)) &&
    (record.providerClass === undefined || (typeof record.providerClass === 'string' && record.providerClass.length <= 256)) &&
    Array.isArray(record.models) && record.models.length > 0 && record.models.length <= 100 &&
    record.models.every((model) => (
      Boolean(model) && typeof model === 'object' &&
      typeof model.id === 'string' && model.id.length > 0 && model.id.length <= 256 &&
      typeof model.label === 'string' && model.label.length > 0 && model.label.length <= 256 &&
      (model.isDefault === undefined || typeof model.isDefault === 'boolean') &&
      Array.isArray(model.efforts) && model.efforts.length <= 16 &&
      model.efforts.every((effort) => typeof effort === 'string' && effort.length > 0 && effort.length <= 64)
    ))
  )
}
