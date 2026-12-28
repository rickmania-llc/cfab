// The stops and unexpected ends that the user has dealt with, in a file of the app's own. No record says anything of it.

import { mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'
import { asObject } from '../../shared/guards'
import type { KnownOfBot } from '../../shared/bots/botStatus'

const FILE_VERSION = 1

export interface SeenStopsDeps {
  file: string
  rename?: (from: string, to: string) => void
}

function textsOf(given: unknown): Map<string, string> {
  return new Map(Object.entries(asObject(given) ?? {}).filter((entry): entry is [string, string] => typeof entry[1] === 'string'))
}

export class SeenStops {
  private readonly file: string
  private readonly rename: (from: string, to: string) => void
  /** Times as the records write them: a stop is known again by its text. */
  private seen = new Map<string, string>()
  private dismissed = new Map<string, string>()

  constructor({ file, rename = renameSync }: SeenStopsDeps) {
    this.file = file
    this.rename = rename
  }

  /** A file that cannot be read counts as empty. */
  load(): void {
    let found: Record<string, unknown> | null = null
    try {
      found = asObject(JSON.parse(readFileSync(this.file, 'utf8')))
    } catch {
      // Missing or broken.
    }
    this.seen = textsOf(found?.seen)
    this.dismissed = textsOf(found?.dismissed)
  }

  /** Forgets every other bot. Null, for records that could not be read, forgets nothing. */
  keepOnly(ids: Set<string> | null): void {
    if (ids === null) return
    for (const kept of [this.seen, this.dismissed]) for (const id of [...kept.keys()]) if (!ids.has(id)) kept.delete(id)
  }

  of(id: string): Pick<KnownOfBot, 'seen' | 'dismissed'> {
    return { seen: this.seen.get(id), dismissed: this.dismissed.get(id) }
  }

  see(id: string, since: string): void {
    this.keep(this.seen, id, since)
  }

  dismiss(id: string, end: string): void {
    this.keep(this.dismissed, id, end)
  }

  private keep(where: Map<string, string>, id: string, at: string): void {
    if (where.get(id) === at) return
    where.set(id, at)
    this.write()
  }

  /** What cannot be written still holds as long as the app runs. */
  private write(): void {
    const temporary = `${this.file}.${process.pid}.tmp`
    const text = JSON.stringify({ version: FILE_VERSION, seen: Object.fromEntries(this.seen), dismissed: Object.fromEntries(this.dismissed) })
    try {
      mkdirSync(dirname(this.file), { recursive: true })
      writeFileSync(temporary, text, { mode: 0o600 })
      this.rename(temporary, this.file)
    } catch (error) {
      console.warn('[bots] what was seen could not be kept:', (error as NodeJS.ErrnoException).code ?? 'unknown')
      rmSync(temporary, { force: true })
    }
  }
}
