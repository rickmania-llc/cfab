// The whole Floor in one read. A feature is read again only when its files have changed.

import { stat } from 'node:fs/promises'
import { nextStep, workOfRun } from '../../shared/bots/nextStep'
import { columnOf, type FloorData, type FloorEpic, type FloorFeature } from '../../shared/bots/columns'
import { latestSignOff } from '../../shared/reviewState'
import { isPaused } from '../../shared/runStatus'
import type { FactoryRunSummary } from '../../shared/types/factory'
import type { Epic, EpicSummary, Feature } from '../../shared/types/planning'
import { featureFrdPath, featureJsonPath, planPath } from './pathResolver'

export interface FloorSources {
  cfabDir: () => Promise<string>
  epics: () => Promise<{ epics: EpicSummary[] }>
  epic: (slug: string) => Promise<Epic | null>
  feature: (epic: string, slug: string) => Promise<Feature | null>
  runs: () => Promise<{ runs: FactoryRunSummary[] }>
}

interface Known {
  stamp: string
  feature: Feature
  planFinished: number | null
  entry?: FloorFeature
}

const AT_ONCE = 16
const FRD_SHOWN = 80

const timeOf = (text: string | null | undefined): number => Date.parse(text ?? '') || 0

async function stampOf(path: string): Promise<{ text: string; at: number | null }> {
  return stat(path).then(({ size, mtimeMs }) => ({ text: `${size} ${mtimeMs}`, at: mtimeMs }), () => ({ text: '-', at: null }))
}

/** Works on the items a few at a time, so that a large store does not open all its files at once. */
async function eachOf<Item, Answer>(items: readonly Item[], act: (item: Item) => Promise<Answer>): Promise<Answer[]> {
  const answers: Answer[] = new Array<Answer>(items.length)
  let next = 0
  await Promise.all(Array.from({ length: Math.min(AT_ONCE, items.length) }, async () => {
    while (next < items.length) {
      const at = next++
      answers[at] = await act(items[at])
    }
  }))
  return answers
}

export class Floor {
  private readonly sources: FloorSources
  private readonly known = new Map<string, Known>()
  private reading: Promise<FloorData> | null = null
  /** Asked for and not begun. */
  private wanted: Promise<FloorData> | null = null
  private drops = 0

  constructor(sources: FloorSources) {
    this.sources = sources
  }

  /** A roadmap can take up the follow-up of a review, which no file of the feature shows. */
  dropForTopic(topic: string): void {
    const epic = /^planning\/([^/]+)\/roadmaps\//.exec(topic)?.[1]
    if (!epic) return
    this.drops += 1
    for (const [key, { feature }] of this.known) {
      if (key.startsWith(`${epic}/`) && feature.factory_runs.some((run) => latestSignOff(run) !== null)) this.known.delete(key)
    }
  }

  dropAll(): void {
    this.drops += 1
    this.known.clear()
  }

  /** Several who ask at the same time get one read. One that already runs may have missed what they ask for. */
  read(): Promise<FloorData> {
    this.wanted ??= Promise.resolve(this.reading).catch(() => null).then(() => {
      this.wanted = null
      this.reading = this.readAll()
      return this.reading
    })
    return this.wanted
  }

  private async readAll(): Promise<FloorData> {
    const [cfabDir, { epics }, { runs }] = await Promise.all([this.sources.cfabDir(), this.sources.epics(), this.sources.runs()])
    const open = await eachOf(epics.filter(({ status }) => status !== 'archived'), ({ slug }) => this.sources.epic(slug).catch(() => null))
    const shown = open.filter((epic) => epic !== null)
    const wanted = shown.flatMap((epic) => epic.features.map(({ slug }) => ({ epic: epic.slug, slug })))
    const features = await eachOf(wanted, ({ epic, slug }) => this.featureOf(cfabDir, epic, slug).catch(() => null))
    const keys = new Set(wanted.map(({ epic, slug }) => `${epic}/${slug}`))
    for (const key of this.known.keys()) if (!keys.has(key)) this.known.delete(key)
    const ofFeature = new Map<string, FactoryRunSummary[]>()
    for (const run of runs) {
      const work = workOfRun(run)
      const key = work && `${work.epic}/${work.feature}`
      if (key) ofFeature.set(key, [...(ofFeature.get(key) ?? []), run])
    }
    return {
      epics: shown.map(({ slug, name, updated_at }): FloorEpic => ({ slug, name, changed: timeOf(updated_at) })),
      features: features.flatMap((known, at) => (known && known.feature.status !== 'archived' ? [this.entryOf(wanted[at].epic, known, ofFeature.get(`${wanted[at].epic}/${wanted[at].slug}`) ?? [])] : []))
    }
  }

  private async featureOf(cfabDir: string, epic: string, slug: string): Promise<Known | null> {
    const key = `${epic}/${slug}`
    const stamps = await Promise.all([featureJsonPath(cfabDir, epic, slug), featureFrdPath(cfabDir, epic, slug)].map(stampOf))
    const stamp = `${cfabDir} ${stamps.map(({ text }) => text).join(' ')}`
    const before = this.known.get(key)
    if (before?.stamp === stamp) return before
    const { drops } = this
    const read = await this.sources.feature(epic, slug)
    if (!read) return null
    const plan = read.plans.filter(({ status }) => status === 'complete').at(-1)
    const planFinished = plan ? (await stampOf(planPath(cfabDir, epic, slug, plan.slug))).at : null
    const known: Known = { stamp, feature: { ...read, frd_content: read.frd_content.trim().slice(0, FRD_SHOWN) }, planFinished }
    if (drops === this.drops) this.known.set(key, known)
    return known
  }

  private entryOf(epic: string, known: Known, runs: FactoryRunSummary[]): FloorFeature {
    const { feature, planFinished } = known
    const facts = { epic, feature, runs }
    const going = runs.find(({ status }) => status === 'running' || status === 'pending')
    const entry: FloorFeature = {
      epic, feature, planFinished, column: columnOf(facts), next: nextStep(facts),
      runs: runs.map(({ run_id, status, epic_slug, feature_slug, plan_path }) => ({ run_id, status, epic_slug, feature_slug, plan_path })),
      changed: Math.max(timeOf(feature.updated_at), ...feature.factory_runs.map(({ completed_at }) => timeOf(completed_at))),
      run: going ? { done: going.requirements_completed, total: going.requirements_total, paused: isPaused(going) } : null
    }
    if (known.entry && JSON.stringify(known.entry) === JSON.stringify(entry)) return known.entry
    known.entry = entry
    return entry
  }
}
