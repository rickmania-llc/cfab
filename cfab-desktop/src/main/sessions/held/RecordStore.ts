// The session records as this app knows them: read at the start, followed by a watch, never written.

import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import type { Clock } from './clock'
import { FolderWatch, type StartWatch } from './folderWatch'
import { PROCESS_LOOK_EVERY_MS } from './limits'
import { privacyFault } from './places'
import type { Processes } from './processes'
import { isLive, parseRecord, type SessionRecordFile } from './record'

const RECORD_NAME = /^([^.].*)\.json$/

export interface StoredRecord {
  record: SessionRecordFile
  /** Its process still ran at the last look. */
  live: boolean
}

export interface RecordFiles {
  list(folder: string): string[]
  read(path: string): string
}

export const systemFiles: RecordFiles = {
  list: (folder) => readdirSync(folder),
  read: (path) => readFileSync(path, 'utf8')
}

export interface RecordStoreDeps {
  records: string
  uid: number
  processes: Processes
  clock: Clock
  watch: StartWatch
  files?: RecordFiles
  onChanged: () => void
  /** A record says that its session runs, and its process is gone. */
  onGone: (id: string) => void
}

function isMissing(error: unknown): boolean {
  return (error as NodeJS.ErrnoException).code === 'ENOENT'
}

export class RecordStore {
  private readonly deps: RecordStoreDeps
  private readonly files: RecordFiles
  private readonly folder: FolderWatch
  private readonly records = new Map<string, StoredRecord>()
  private readonly unreadable = new Set<string>()
  private readonly reportedGone = new Set<string>()
  private refusal: string | null = null
  private wasRead = false
  private stopLooking: (() => void) | null = null

  constructor(deps: RecordStoreDeps) {
    this.deps = deps
    this.files = deps.files ?? systemFiles
    this.folder = new FolderWatch(deps.records, deps.watch, deps.clock, {
      onName: (name) => this.changed(name),
      onWhole: () => this.readAll(),
      onUnwatched: () => this.readAll()
    })
  }

  /** The watch comes first, or a record written in between would be missed. */
  start(): void {
    this.folder.refresh()
    this.readAll()
  }

  stop(): void {
    this.folder.close()
    this.stopLooking?.()
    this.stopLooking = null
  }

  /** Reads the whole folder again. */
  readAll(): void {
    this.folder.refresh()
    this.refusal = this.faultOfFolders()
    const names = this.refusal === null ? this.names() : []
    if (names !== null) {
      const ids = new Set(names.flatMap((name) => RECORD_NAME.exec(name)?.[1] ?? []))
      for (const id of [...this.records.keys(), ...this.unreadable]) if (!ids.has(id)) this.forget(id)
      for (const id of ids) this.read(id)
    }
    this.wasRead = names !== null && this.refusal === null
    this.lookLater()
    this.deps.onChanged()
  }

  all(): StoredRecord[] {
    return [...this.records.values()]
  }

  get(id: string): SessionRecordFile | undefined {
    return this.records.get(id)?.record
  }

  unreadableCount(): number {
    return this.unreadable.size
  }

  /** IDs of every record file, those that cannot be read included; null when the folder could not be read. */
  knownIds(): Set<string> | null {
    return this.wasRead ? new Set([...this.records.keys(), ...this.unreadable]) : null
  }

  /** Why the records are not read, naming the folder, or null. */
  refusedBecause(): string | null {
    return this.refusal
  }

  private faultOfFolders(): string | null {
    for (const path of [dirname(this.deps.records), this.deps.records]) {
      const fault = privacyFault(path, this.deps.uid)
      if (fault) return `${path} ${fault}`
    }
    return null
  }

  private names(): string[] | null {
    try {
      return this.files.list(this.deps.records)
    } catch (error) {
      if (isMissing(error)) return []
      this.refusal = `${this.deps.records} cannot be read (${(error as NodeJS.ErrnoException).code ?? 'unknown'})`
      return null
    }
  }

  private changed(name: string): void {
    const id = RECORD_NAME.exec(name)?.[1]
    if (!id || this.refusal !== null) return
    this.read(id)
    this.lookLater()
    this.deps.onChanged()
  }

  private forget(id: string): void {
    this.records.delete(id)
    this.unreadable.delete(id)
    this.reportedGone.delete(id)
  }

  private read(id: string): void {
    let text: string
    try {
      text = this.files.read(join(this.deps.records, `${id}.json`))
    } catch (error) {
      this.forget(id)
      if (!isMissing(error)) this.unreadable.add(id)
      return
    }
    const record = parseRecord(text, id)
    if (record === null) {
      this.forget(id)
      this.unreadable.add(id)
      return
    }
    this.unreadable.delete(id)
    const entry = { record, live: !record.ended && isLive(record, this.deps.processes) }
    this.records.set(id, entry)
    if (record.ended || entry.live) this.reportedGone.delete(id)
    else this.reportGone(id)
  }

  /** Once for each time a process goes, not at every look. */
  private reportGone(id: string): void {
    if (this.reportedGone.has(id)) return
    this.reportedGone.add(id)
    this.deps.onGone(id)
  }

  private lookLater(): void {
    const someRun = this.all().some((entry) => entry.live)
    if (!someRun) {
      this.stopLooking?.()
      this.stopLooking = null
    } else this.stopLooking ??= this.deps.clock.after(PROCESS_LOOK_EVERY_MS, () => this.look())
  }

  private look(): void {
    this.stopLooking = null
    let changed = false
    for (const [id, entry] of this.records) {
      if (!entry.live || isLive(entry.record, this.deps.processes)) continue
      entry.live = false
      changed = true
      this.reportGone(id)
    }
    this.lookLater()
    if (changed) this.deps.onChanged()
  }
}
