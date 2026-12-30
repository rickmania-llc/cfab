// The backlog reads behind the `backlog.*` channels: calls shared between callers who ask the same, answers kept until
// a watcher topic drops them, and at most four `cfab` processes at once.

import type { DataResult } from '../cli/envelope'
import {
  asBacklogChanges, asBacklogCounts, asBacklogItem, asBacklogList, asBacklogProposal, asBacklogProposals, asBacklogTrail, asPastRuns,
  type BacklogApi, type BacklogChanges, type BacklogItem, type BacklogProposal, type BacklogRead, type BacklogRow, type BacklogTrail,
  type PastRuns, type ProjectCounts, type ProposalSummary, type TrailOf
} from '../../shared/backlogShapes'
import { isItemName, isProjectId, isProposalId, itemOf } from '../../shared/backlog/backlogIds'

/** `CliInvoker` satisfies it; *words* are what stands behind `cfab backlog`. */
export interface BacklogSource {
  readBacklog(words: string[]): Promise<DataResult<unknown>>
}

interface Question<T> {
  words: string[]
  /** The project whose changes make the answer old; nothing for an answer about all of them. */
  project: string | null
  /** Whether the answer also depends on features and runs. */
  planning?: boolean
  runs?: string
  /** False for an answer that depends on the repository, which nothing here watches. */
  isKept?: boolean
  narrow: (data: unknown) => T | null
}

export interface BacklogReaderDeps {
  getCfabDir: () => Promise<string>
  source: BacklogSource
}

const MAX_CALLS = 4
const NOT_THERE = new Set(['unknown_project', 'unknown_item', 'unknown_proposal', 'unknown_run', 'unknown_feature'])
const RUN_ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/

const noName = (what: string): { state: 'not_found'; message: string } => ({ state: 'not_found', message: `This is no name of ${what}.` })

export function toBacklogRead<T>(result: DataResult<unknown>, narrow: (data: unknown) => T | null): BacklogRead<T> {
  if (result.ok) {
    const data = narrow(result.data)
    return data === null ? { state: 'invalid', message: `cfab answered ${result.verb} in a shape this desktop does not know` } : { state: 'ok', data }
  }
  const message = result.message ?? `cfab ${result.verb} failed`
  if (result.code === 'UNKNOWN_VERB' || result.code === 'USAGE_ERROR') return { state: 'unavailable' }
  if (NOT_THERE.has(String(result.details?.reason))) return { state: 'not_found', message }
  return { state: result.code === 'INTEGRITY_ERROR' ? 'invalid' : 'error', message }
}

function isOld({ project, planning, runs, words }: Question<unknown>, topic: string): boolean {
  if (topic === 'planning/*') return planning === true
  const run = /^factory\/runs\/([^/]+)\/\*$/.exec(topic)
  if (run) return runs === '*' || runs === run[1]
  const isOfAll = words[0] === 'counts' || words[0] === 'trail'
  const changed = /^backlogs\/([^/]+)\/\*$/.exec(topic)
  return changed ? isOfAll || project === changed[1] : isOfAll && topic === 'backlogs/*'
}

export class BacklogReader implements BacklogApi {
  private readonly questions = new Map<string, Question<unknown>>()
  private readonly kept = new Map<string, BacklogRead<unknown>>()
  private readonly calls = new Map<string, Promise<BacklogRead<unknown>>>()
  private readonly generations = new Map<string, number>()
  private readonly tooOld = new Set<string>()
  private readonly waiting: (() => void)[] = []
  private running = 0

  private readonly deps: BacklogReaderDeps

  constructor(deps: BacklogReaderDeps) {
    this.deps = deps
  }

  counts(): Promise<BacklogRead<ProjectCounts[]>> {
    return this.ask({ words: ['counts'], project: null, narrow: asBacklogCounts })
  }

  async list(project: string): Promise<BacklogRead<BacklogRow[]>> {
    if (!isProjectId(project)) return noName('a project')
    return this.ask({ words: ['list', project, '--state', 'all', '--with-text'], project, planning: true, narrow: asBacklogList })
  }

  async item(name: string): Promise<BacklogRead<BacklogItem>> {
    const item = itemOf(name)
    if (!item) return noName('an item')
    return this.ask({ words: ['show', name], project: item.project, planning: true, narrow: asBacklogItem })
  }

  async changes(project: string, items: string[]): Promise<BacklogRead<BacklogChanges>> {
    if (!isProjectId(project)) return noName('a project')
    if (!Array.isArray(items) || !items.every(isItemName)) return noName('an item')
    return this.ask({ words: ['changes', project, ...items], project, isKept: false, narrow: asBacklogChanges })
  }

  async trail(of: TrailOf): Promise<BacklogRead<BacklogTrail>> {
    if ('run' in of) {
      if (!RUN_ID.test(of.run)) return noName('a run')
      return this.ask({ words: ['trail', '--run', of.run], project: null, planning: true, runs: of.run, narrow: asBacklogTrail })
    }
    if (!isProjectId(of.epic) || !isProjectId(of.feature)) return noName('a feature')
    return this.ask({ words: ['trail', '--feature', `${of.epic}/${of.feature}`], project: null, planning: true, narrow: asBacklogTrail })
  }

  async proposals(project: string): Promise<BacklogRead<ProposalSummary[]>> {
    if (!isProjectId(project)) return noName('a project')
    return this.ask({ words: ['proposals', project], project, narrow: asBacklogProposals })
  }

  async proposal(project: string, id: string): Promise<BacklogRead<BacklogProposal>> {
    if (!isProjectId(project)) return noName('a project')
    if (!isProposalId(id)) return noName('a comparison or a first fill')
    return this.ask({ words: ['proposal', project, id], project, narrow: asBacklogProposal })
  }

  async pastRuns(project: string): Promise<BacklogRead<PastRuns>> {
    if (!isProjectId(project)) return noName('a project')
    return this.ask({ words: ['gather', project, '--count'], project, planning: true, runs: '*', narrow: asPastRuns })
  }

  dropForTopic(topic: string): void {
    for (const [key, question] of this.questions) if (isOld(question, topic)) this.drop(key)
  }

  dropAll(): void {
    for (const key of this.questions.keys()) this.drop(key)
    this.tooOld.clear()
  }

  // An answer that was on its way when its key was dropped may be older than the change, so it is never kept.
  private drop(key: string): void {
    this.generations.set(key, (this.generations.get(key) ?? 0) + 1)
    this.kept.delete(key)
    this.calls.delete(key)
  }

  private async ask<T>(question: Question<T>): Promise<BacklogRead<T>> {
    const store = await this.deps.getCfabDir()
    if (this.tooOld.has(store)) return { state: 'unavailable' }
    const key = [store, ...question.words].join('\0')
    const known = this.kept.get(key) ?? this.calls.get(key)
    if (known) return known as Promise<BacklogRead<T>> | BacklogRead<T>

    this.questions.set(key, question)
    const generation = this.generations.get(key) ?? 0
    const call = this.limited(() => this.deps.source.readBacklog(question.words))
      .then((result) => toBacklogRead(result, question.narrow))
      .catch((error: unknown): BacklogRead<T> => ({ state: 'error', message: error instanceof Error ? error.message : String(error) }))
      .then((read) => {
        if (this.calls.get(key) === call) this.calls.delete(key)
        if ((this.generations.get(key) ?? 0) === generation) this.keep(store, key, question, read)
        return read
      })
    this.calls.set(key, call)
    return call
  }

  private keep(store: string, key: string, question: Question<unknown>, read: BacklogRead<unknown>): void {
    if (read.state === 'unavailable') this.tooOld.add(store)
    else if (read.state === 'ok' && question.isKept !== false) this.kept.set(key, read)
  }

  private async limited<T>(call: () => Promise<T>): Promise<T> {
    if (this.running >= MAX_CALLS) await new Promise<void>((resolve) => this.waiting.push(resolve))
    else this.running += 1
    try {
      return await call()
    } finally {
      const next = this.waiting.shift()
      if (next) next()
      else this.running -= 1
    }
  }
}
