// How far an index is, asked of the CLI only while a screen shows the bot that makes it.

import { asNumber, asObject } from '../../shared/guards'
import { INDEX_COUNT_EVERY_MS, INDEX_SHOWN_FOR_MS } from '../../shared/sessionLimits'
import type { Clock } from './held/clock'

export interface IndexCount {
  mapped: number
  total: number | null
  units?: { done: number; total: number }
  files?: number
  finished?: string[]
}

const AT_THE_END = { overview_md: 'Overview', tech_stack_md: 'Tech stack', index_json: 'Components' }

export interface IndexProgressDeps {
  clock: Clock
  /** The data of `cfab index progress`, or null. */
  read: (project: string) => Promise<unknown>
  onChanged: () => void
}

interface Counted {
  count: IndexCount | null
  /** When it was last asked. */
  askedAt: number
  isStale: boolean
  shownUntil: number
  stopNext: (() => void) | null
}

/** Null for something that is no count. */
export function countOf(given: unknown): IndexCount | null {
  const told = asObject(given)
  const directories = asObject(told?.directories)
  const mapped = asNumber(directories?.documented)
  if (mapped === null) return null
  const [units, files, finalize] = [asObject(told?.units), asNumber(told?.files_total), asObject(told?.finalize)]
  const [total, remaining] = [asNumber(units?.total), asNumber(units?.remaining)]
  return {
    mapped, total: asNumber(directories?.total),
    ...(total !== null && remaining !== null ? { units: { done: total - remaining, total } } : {}),
    ...(files !== null ? { files } : {}),
    ...(finalize ? { finished: Object.entries(AT_THE_END).filter(([key]) => finalize[key] === true).map(([, name]) => name) } : {})
  }
}

export class IndexProgress {
  private readonly deps: IndexProgressDeps
  private readonly projects = new Map<string, Counted>()
  /** One call at a time for all of them. */
  private line: Promise<void> = Promise.resolve()

  constructor(deps: IndexProgressDeps) {
    this.deps = deps
  }

  of(project: string): IndexCount | null {
    return this.projects.get(project)?.count ?? null
  }

  /** A screen shows it. It says so again and again while it does. */
  shown(project: string): void {
    const known = this.projects.get(project) ?? { count: null, askedAt: -Infinity, isStale: true, shownUntil: 0, stopNext: null }
    this.projects.set(project, known)
    known.shownUntil = this.deps.clock.now() + INDEX_SHOWN_FOR_MS
    this.askWhenDue(project, known)
  }

  /** Something in its knowledge is different. */
  changed(project: string): void {
    const known = this.projects.get(project)
    if (!known) return
    known.isStale = true
    this.askWhenDue(project, known)
  }

  private askWhenDue(project: string, known: Counted): void {
    const { clock } = this.deps
    if (!known.isStale || known.stopNext || clock.now() > known.shownUntil) return
    const wait = known.askedAt + INDEX_COUNT_EVERY_MS - clock.now()
    if (wait <= 0) return this.ask(project, known)
    known.stopNext = clock.after(wait, () => {
      known.stopNext = null
      this.askWhenDue(project, known)
    })
  }

  private ask(project: string, known: Counted): void {
    known.askedAt = this.deps.clock.now()
    known.isStale = false
    this.line = this.line.then(async () => {
      const count = countOf(await this.deps.read(project).catch(() => null))
      if (count === null || JSON.stringify(count) === JSON.stringify(known.count)) return
      known.count = count
      this.deps.onChanged()
    })
  }
}
