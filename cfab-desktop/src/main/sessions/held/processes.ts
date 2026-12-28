// Facts about processes, read from a process folder that is passed in, by the rules of the runtime's `procs.py`.

import { readdirSync, readFileSync, readlinkSync } from 'node:fs'
import { basename, join } from 'node:path'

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

  /** The names of the programs below a process, each once; their arguments may hold what nobody should see. */
  programsBelow(pid: number): string[] {
    const names = this.trees([pid])[0].slice(1).map((each) => this.programName(each))
    return [...new Set(names.filter((name) => name !== ''))].sort()
  }

  /** The memory of each process and everything below it, in bytes; what ends meanwhile counts nothing. */
  memoryOf(pids: number[]): number[] {
    return this.trees(pids).map((tree) => tree.reduce((sum, pid) => sum + this.memory(pid), 0))
  }

  /** Each process with everything below it. */
  private trees(pids: number[]): number[][] {
    const children = new Map<number, number[]>()
    for (const name of pids.length > 0 ? this.names() : []) {
      const parent = this.facts(Number(name))?.parent
      if (parent) children.set(parent, [...(children.get(parent) ?? []), Number(name)])
    }
    return pids.map((pid) => {
      const tree = new Set([pid])
      for (const each of tree) for (const child of children.get(each) ?? []) tree.add(child)
      return [...tree]
    })
  }

  private names(): string[] {
    try {
      return readdirSync(this.folder).filter((name) => /^\d+$/.test(name))
    } catch {
      return []
    }
  }

  private programName(pid: number): string {
    try {
      return basename(readlinkSync(join(this.folder, String(pid), 'exe')))
    } catch {
      return ''
    }
  }

  /** A process's share of the memory it uses, or all it uses where the share cannot be read. */
  private memory(pid: number): number {
    for (const [name, field] of [['smaps_rollup', /^Pss:\s+(\d+)/m], ['status', /^VmRSS:\s+(\d+)/m]] as const) {
      const found = field.exec(readText(join(this.folder, String(pid), name)) ?? '')
      if (found) return Number(found[1]) * 1024
    }
    return 0
  }

  argv(pid: number): string[] {
    const raw = readText(join(this.folder, String(pid), 'cmdline'))
    return raw ? Buffer.from(raw, 'latin1').toString('utf8').replace(/\0+$/, '').split('\0') : []
  }
}
