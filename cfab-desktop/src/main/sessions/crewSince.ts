// What Crew shows besides the bots: the finished runs that wait for a review, and what is new since the last visit.

import { isTerminal } from '../../shared/runStatus'
import { nextStep, unsignedRuns, workOfRun } from '../../shared/bots/nextStep'
import { changedRuns, pictureOf, sinceLine, type RunNow } from '../../shared/bots/sinceLine'
import type { BotsApi, RunToReview, SessionInfo } from '../../shared/ipc'
import type { FactoryRunSummary } from '../../shared/types/factory'
import type { Epic, Feature } from '../../shared/types/planning'
import type { Clock } from './held/clock'
import { timeOf } from './held/record'
import type { SeenStops } from './seenStops'

export interface CrewSinceDeps {
  seen: SeenStops
  clock: Pick<Clock, 'now'>
  /** The ended ones too. */
  bots: () => Promise<SessionInfo[]>
  runs: () => Promise<FactoryRunSummary[]>
  feature: (epic: string, slug: string) => Promise<Feature | null>
  epic: (slug: string) => Promise<Pick<Epic, 'features'> | null>
  onChanged: () => void
}

export class CrewSince implements BotsApi {
  private readonly deps: CrewSinceDeps
  /** Kept until the store changes, so that a question reads no feature again. */
  private features = new Map<string, Promise<Feature | null>>()
  private runs: Promise<FactoryRunSummary[]> | null = null

  constructor(deps: CrewSinceDeps) {
    this.deps = deps
  }

  storeChanged(): void {
    this.features.clear()
    this.runs = null
    this.deps.onChanged()
  }

  async runsToReview(): Promise<RunToReview[]> {
    const { seen } = this.deps
    const runs = await this.knownRuns()
    const fresh = new Map<string, FactoryRunSummary>()
    const works = new Map<string, { epic: string; feature: string }>()
    for (const run of runs) {
      const work = workOfRun(run)
      if (!work || !isTerminal(run.status) || !run.completed_at || !(timeOf(run.completed_at) >= seen.firstStart) || seen.isRunDismissed(run.run_id)) continue
      fresh.set(run.run_id, run)
      works.set(`${work.epic}/${work.feature}`, work)
    }
    const found = await Promise.all([...works].map(async ([key, { epic, feature: slug }]): Promise<[number, RunToReview] | null> => {
      const feature = await this.featureOf(key, epic, slug)
      if (!feature || nextStep({ epic, feature, runs })?.job !== 'review') return null
      const run = unsignedRuns(feature).map(({ run_id }) => fresh.get(run_id)).find((each) => each !== undefined)
      if (!run) return null
      const { run_id, test_status, session, completed_at } = run
      return [timeOf(completed_at), { epic, feature: slug, name: feature.name, runId: run_id, testStatus: test_status, bot: session?.id ?? null }]
    }))
    const all = found.filter((entry) => entry !== null)
    if (all.some(([, { bot }]) => bot === null)) {
      const bots = await this.deps.bots()
      for (const [, entry] of all) entry.bot ??= bots.find(({ run, link }) => run?.id === entry.runId || link?.runId === entry.runId)?.id ?? null
    }
    return all.sort(([one], [other]) => one - other).map(([, entry]) => entry)
  }

  async dismissRun(runId: string): Promise<void> {
    if (typeof runId !== 'string' || !runId) return
    this.deps.seen.dismissRun(runId)
    this.deps.onChanged()
  }

  async sinceLast(): Promise<string | null> {
    const { picture } = this.deps.seen
    if (!picture) {
      await this.clearSince()
      return null
    }
    const [bots, runs] = await Promise.all([this.deps.bots(), this.deps.runs()])
    const names = await this.namesOf(changedRuns(picture, runs))
    return sinceLine(picture, bots, runs, (run) => names.get(run.run_id) ?? run.feature_slug ?? run.run_id)
  }

  async clearSince(): Promise<void> {
    const at = this.deps.clock.now()
    const [bots, runs] = await Promise.all([this.deps.bots(), this.deps.runs()])
    this.deps.seen.keepPicture(pictureOf(bots, runs, at))
  }

  /** Every change of a bot asks for the runs to review, and reading the runs opens a file for each. */
  private knownRuns(): Promise<FactoryRunSummary[]> {
    if (!this.runs) {
      const read = this.deps.runs()
      this.runs = read
      read.catch(() => { if (this.runs === read) this.runs = null })
    }
    return this.runs
  }

  private featureOf(key: string, epic: string, slug: string): Promise<Feature | null> {
    const known = this.features.get(key) ?? this.deps.feature(epic, slug).catch(() => null)
    this.features.set(key, known)
    return known
  }

  private async namesOf(runs: readonly RunNow[]): Promise<Map<string, string>> {
    const epics = new Set(runs.flatMap(({ epic_slug }) => epic_slug ?? []))
    const titles = new Map<string, string>()
    await Promise.all([...epics].map(async (epic) => {
      const read = await this.deps.epic(epic).catch(() => null)
      for (const { slug, name } of read?.features ?? []) titles.set(`${epic}/${slug}`, name)
    }))
    return new Map(runs.flatMap(({ run_id, epic_slug, feature_slug }) => {
      const title = titles.get(`${epic_slug}/${feature_slug}`)
      return title ? [[run_id, title] as const] : []
    }))
  }
}
