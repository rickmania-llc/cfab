// Finds the follow-ups of reviews that were signed before a run said itself whether it has one, by the rules of the
// roadmap that the feature is on.

import { join } from 'node:path'
import type { FactoryRunRef, Feature } from '../../shared/types/planning'
import type { RoadmapSummary } from '../../shared/types/roadmap'
import { latestSignOff } from '../../shared/reviewState'
import { factoryRunsDir } from './pathResolver'
import { readArtifact } from './readArtifact'
import type { RoadmapReader } from './roadmapReader'
import { isSafeSegment } from './safeSegment'

type Reader = Pick<RoadmapReader, 'getRoadmaps' | 'getFeatureRoadmapItems' | 'getRoadmapLog'>

/** A time without a zone is in UTC, as the CLI reads it. */
function timeOf(text: string | null | undefined): number {
  if (!text) return NaN
  return Date.parse(/(Z|[+-]\d\d:?\d\d)$/i.test(text) ? text : `${text}Z`)
}

async function saysNone(cfabDir: string, feature: Feature, runId: string): Promise<boolean> {
  if (!isSafeSegment(runId)) return true
  for (const folder of [join(feature.folder, 'factory-runs', runId), join(factoryRunsDir(cfabDir), runId)]) {
    const file = await readArtifact(join(folder, 'backlog-handoff.md'))
    if (file.exists) return file.content.trim() === '(none)'
  }
  return false
}

/** The roadmaps of the epic that can be read and have the feature. */
async function roadmapsWith(reader: Reader, epic: string, feature: string): Promise<RoadmapSummary[]> {
  const list = await reader.getRoadmaps()
  const own = list.state === 'ok' ? list.data.filter((entry): entry is RoadmapSummary => entry.valid && entry.epic === epic) : []
  if (own.length === 0) return []
  const links = await reader.getFeatureRoadmapItems(epic, feature)
  const linked = new Set(links.state === 'ok' ? links.data.items.map(({ roadmap }) => roadmap) : [])
  return own.filter(({ slug }) => linked.has(slug))
}

/** What each roadmap has absorbed, as run and signature. Null for a log that cannot be read. */
async function absorbedBy(reader: Reader, { epic, slug }: RoadmapSummary): Promise<Set<string> | null> {
  const log = await reader.getRoadmapLog(epic, slug)
  if (log.state !== 'ok') return null
  return new Set(log.data.entries.flatMap(({ absorbed }) => absorbed.map(({ run_id, signed_at }) => `${run_id} ${signed_at}`)))
}

/** The feature with the roadmap of each open follow-up, and with the old ones that a roadmap still waits for. */
export async function withFollowUps(reader: Reader, cfabDir: string, epic: string, feature: Feature): Promise<Feature> {
  const isAsked = (run: FactoryRunRef): boolean => latestSignOff(run) !== null && (!run.hand_off || run.hand_off.state === 'open')
  if (feature.type === 'dev_frd' || !feature.factory_runs.some(isAsked)) return feature
  const roadmaps = await roadmapsWith(reader, epic, feature.slug)
  if (roadmaps.length === 0) return feature
  const absorbed = await Promise.all(roadmaps.map((roadmap) => absorbedBy(reader, roadmap)))
  const factoryRuns = await Promise.all(feature.factory_runs.map(async (run) => {
    if (!isAsked(run)) return run
    if (run.hand_off) return { ...run, follow_up: { roadmap: roadmaps[0].slug } }
    const signed = latestSignOff(run)?.signed_at
    const waiting = roadmaps.find(({ created_at }, at) => timeOf(signed) >= timeOf(created_at) && absorbed[at]?.has(`${run.run_id} ${signed}`) === false)
    return waiting && !(await saysNone(cfabDir, feature, run.run_id)) ? { ...run, follow_up: { roadmap: waiting.slug } } : run
  }))
  return { ...feature, factory_runs: factoryRuns }
}
