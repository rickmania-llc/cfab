// The roadmap reads behind the `store.*` roadmap channels: CLI spawns shared between concurrent callers,
// cached until a watcher topic drops them, and at most four at once.

import type { DataResult } from '../cli/envelope'
import type {
  FeatureRoadmapItems,
  RoadmapListEntry,
  RoadmapLog,
  RoadmapRead,
  RoadmapView
} from '../../shared/types/roadmap'
import { asRoadmapItems, asRoadmapList, asRoadmapLog, asRoadmapView } from '../../shared/roadmapShapes'
import { isEpicArg, isFeatureArg, isRoadmapSlug } from '../../shared/roadmap/roadmapIds'
import { toRoadmapRead } from './roadmapRead'

/** The four CLI reads; `CliInvoker` satisfies it. */
export interface RoadmapViewSource {
  listRoadmaps(): Promise<DataResult<unknown>>
  showRoadmap(epic: string, slug: string): Promise<DataResult<unknown>>
  showRoadmapLog(epic: string, slug: string): Promise<DataResult<unknown>>
  showFeature(epic: string, feature: string): Promise<DataResult<unknown>>
}

export interface RoadmapRunSummary {
  run_id: string
  raw_status: string | null
}

export interface RoadmapReaderDeps {
  getCfabDir: () => Promise<string>
  source?: RoadmapViewSource
  readRuns: (cfabDir: string) => Promise<{ runs: RoadmapRunSummary[] }>
}

type Scope =
  | { kind: 'list' }
  | { kind: 'roadmap'; epic: string; slug: string }
  | { kind: 'log'; epic: string; slug: string }
  | { kind: 'feature'; epic: string; feature: string }

interface Stored {
  value: RoadmapRead<unknown>
  runSet: string
}

interface InFlight {
  promise: Promise<RoadmapRead<unknown>>
  runSet: string
}

type Availability = 'available' | 'unavailable'

const MAX_SPAWNS = 4
const CLI_TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled'])
const UNAVAILABLE = { state: 'unavailable' } as const

function badArgument(): { state: 'not_found'; available: string[]; availableKind: null } {
  return { state: 'not_found', available: [], availableKind: null }
}

function matches(scope: Scope, topic: string): boolean {
  switch (scope.kind) {
    case 'list':
      return topic === 'planning/*'
    case 'roadmap':
      return topic === `planning/${scope.epic}` || topic === `planning/${scope.epic}/roadmaps/${scope.slug}/*`
    case 'log':
      return topic === `planning/${scope.epic}/roadmaps/${scope.slug}/*`
    case 'feature':
      return topic === `planning/${scope.epic}` || topic === `planning/${scope.epic}/features/${scope.feature}/*`
  }
}

export class RoadmapReader {
  private readonly deps: RoadmapReaderDeps
  private readonly scopes = new Map<string, Scope>()
  private readonly generations = new Map<string, number>()
  private readonly stored = new Map<string, Stored>()
  private readonly inFlight = new Map<string, InFlight>()
  private readonly availability = new Map<string, Availability>()
  private readonly runScans = new Map<string, Promise<string>>()
  private readonly waiting: (() => void)[] = []
  private running = 0

  constructor(deps: RoadmapReaderDeps) {
    this.deps = deps
  }

  async getRoadmaps(): Promise<RoadmapRead<RoadmapListEntry[]>> {
    return this.read(['list', 'roadmaps'], { kind: 'list' }, '', (source) => source.listRoadmaps(), asRoadmapList)
  }

  async getRoadmap(epic: string, slug: string): Promise<RoadmapRead<RoadmapView>> {
    if (!isEpicArg(epic) || !isRoadmapSlug(slug)) return badArgument()
    if (!this.deps.source) return UNAVAILABLE
    const runSet = await this.unfinishedRuns(await this.deps.getCfabDir())
    return this.read(['show', 'roadmap', epic, slug], { kind: 'roadmap', epic, slug }, runSet,
      (source) => source.showRoadmap(epic, slug), asRoadmapView)
  }

  async getRoadmapLog(epic: string, slug: string): Promise<RoadmapRead<RoadmapLog>> {
    if (!isEpicArg(epic) || !isRoadmapSlug(slug)) return badArgument()
    return this.read(['show', 'roadmap-log', epic, slug], { kind: 'log', epic, slug }, '',
      (source) => source.showRoadmapLog(epic, slug), asRoadmapLog)
  }

  async getFeatureRoadmapItems(epic: string, feature: string): Promise<RoadmapRead<FeatureRoadmapItems>> {
    if (!isEpicArg(epic) || !isFeatureArg(feature)) return badArgument()
    return this.read(['show', 'feature', epic, feature], { kind: 'feature', epic, feature }, '',
      (source) => source.showFeature(epic, feature), asRoadmapItems)
  }

  dropForTopic(topic: string): void {
    for (const [key, scope] of this.scopes) {
      if (matches(scope, topic)) this.drop(key)
    }
  }

  dropAll(): void {
    for (const key of this.scopes.keys()) this.drop(key)
    this.availability.clear()
  }

  // A result whose key was dropped while it was in flight may predate the write, so it is never stored.
  private drop(key: string): void {
    this.generations.set(key, (this.generations.get(key) ?? 0) + 1)
    this.stored.delete(key)
    this.inFlight.delete(key)
  }

  private async read<T>(
    argv: string[],
    scope: Scope,
    runSet: string,
    call: (source: RoadmapViewSource) => Promise<DataResult<unknown>>,
    narrow: (data: unknown) => T | null
  ): Promise<RoadmapRead<T>> {
    const source = this.deps.source
    if (!source) return UNAVAILABLE
    const dir = await this.deps.getCfabDir()
    if (this.availability.get(dir) === 'unavailable') return UNAVAILABLE
    const key = `${dir}\0${argv.join('\0')}`
    const stored = this.stored.get(key)
    if (stored && stored.runSet === runSet) return stored.value as RoadmapRead<T>
    const pending = this.inFlight.get(key)
    if (pending && pending.runSet === runSet) return pending.promise as Promise<RoadmapRead<T>>

    this.scopes.set(key, scope)
    const generation = this.generations.get(key) ?? 0
    const promise = this.limited(() => call(source))
      .then((result) => this.resolve(scope, result, narrow))
      .catch((error: unknown): RoadmapRead<T> => ({ state: 'error', message: error instanceof Error ? error.message : String(error) }))
      .then((value) => {
        if (this.inFlight.get(key)?.promise === promise) this.inFlight.delete(key)
        if ((this.generations.get(key) ?? 0) === generation) this.settle(dir, key, scope, runSet, value)
        return value
      })
    this.inFlight.set(key, { promise, runSet })
    return promise
  }

  private resolve<T>(scope: Scope, result: DataResult<unknown>, narrow: (data: unknown) => T | null): RoadmapRead<T> {
    if (scope.kind === 'feature' && result.ok && asRoadmapItems(result.data) === null) return UNAVAILABLE
    return toRoadmapRead(result, narrow)
  }

  private settle(dir: string, key: string, scope: Scope, runSet: string, value: RoadmapRead<unknown>): void {
    if (scope.kind !== 'feature') {
      if (value.state === 'unavailable') this.availability.set(dir, 'unavailable')
      else if (value.state === 'ok') this.availability.set(dir, 'available')
    }
    if (value.state !== 'error' && !(value.state === 'unavailable' && scope.kind !== 'feature')) {
      this.stored.set(key, { value, runSet })
    }
  }

  private async limited<R>(task: () => Promise<R>): Promise<R> {
    if (this.running >= MAX_SPAWNS) await new Promise<void>((resolve) => this.waiting.push(resolve))
    else this.running += 1
    try {
      return await task()
    } finally {
      const next = this.waiting.shift()
      if (next) next()
      else this.running -= 1
    }
  }

  private unfinishedRuns(dir: string): Promise<string> {
    const pending = this.runScans.get(dir)
    if (pending) return pending
    const scan = this.deps.readRuns(dir)
      // The CLI's own terminal set decides, not isTerminal, which also counts completed_with_findings.
      .then(({ runs }) => runs
        .filter((run) => run.raw_status === null || !CLI_TERMINAL_STATUSES.has(run.raw_status))
        .map((run) => run.run_id)
        .sort()
        .join('\0'))
      .catch(() => '')
      .finally(() => this.runScans.delete(dir))
    this.runScans.set(dir, scan)
    return scan
  }
}
