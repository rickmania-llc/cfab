// Facts about processes, read from a process folder that is passed in, by the rules of the runtime's `procs.py`.

import { readFileSync } from 'node:fs'
import { join } from 'node:path'

export interface ProcessIdentity {
  pid?: unknown
  start?: unknown
  boot?: unknown
}

export interface ProcessFacts {
  parent: number
  state: string
  start: number
}

function readText(path: string): string | null {
  try {
    return readFileSync(path, 'latin1')
  } catch {
    return null
  }
}

export class Processes {
  private readonly folder: string

  constructor(folder: string) {
    this.folder = folder
  }

  bootId(): string {
    return (readText(join(this.folder, 'sys/kernel/random/boot_id')) ?? '').trim()
  }

  /** A program's name may hold spaces and brackets, so the fields count from the last bracket. */
  facts(pid: number): ProcessFacts | null {
    const raw = readText(join(this.folder, String(pid), 'stat'))
    const end = raw?.lastIndexOf(')') ?? -1
    if (!raw || end < 0) return null
    const fields = raw.slice(end + 1).trim().split(/\s+/)
    const parent = Number(fields[1])
    const start = Number(fields[19])
    return Number.isInteger(parent) && Number.isInteger(start) ? { parent, state: fields[0], start } : null
  }

  /** Whether that very process still runs; one that ended and was not collected yet does not. */
  isAlive(who: ProcessIdentity | null | undefined): boolean {
    const pid = who?.pid
    if (typeof pid !== 'number' || !Number.isInteger(pid) || pid <= 0) return false
    const found = this.facts(pid)
    return found !== null && found.state !== 'Z' && found.state !== 'X' && found.start === who?.start && who?.boot === this.bootId()
  }

  argv(pid: number): string[] {
    const raw = readText(join(this.folder, String(pid), 'cmdline'))
    return raw ? Buffer.from(raw, 'latin1').toString('utf8').replace(/\0+$/, '').split('\0') : []
  }
}
