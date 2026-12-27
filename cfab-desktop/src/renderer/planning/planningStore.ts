// The planning store reads and CLI writes the planning hooks call; a refused write throws a CliCommandError.
import type {
  DocumentContent,
  Epic,
  EpicListResponse,
  EpicSelectionData,
  EpicsFilter,
  Feature,
  FeatureSummary,
  GrailDocument,
  Quest,
  ReportType,
  RunMirrorEntry,
  ShardDocument
} from '../../shared/types/planning'
import type { CliResult } from '../../shared/types/cli'
import type { FeatureRoadmapItems, RoadmapListEntry, RoadmapLog, RoadmapRead, RoadmapView } from '../../shared/types/roadmap'
import { unwrapCliResult } from '../cliError'

function unwrap(result: CliResult, verb: string): void {
  unwrapCliResult(result, verb)
}

export function getEpics(filter?: EpicsFilter): Promise<EpicListResponse> {
  return window.cfab.store.getEpics(filter)
}

export function getEpic(slug: string): Promise<Epic | null> {
  return window.cfab.store.getEpic(slug)
}

export function getEpicExportData(slug: string): Promise<EpicSelectionData | null> {
  return window.cfab.store.getEpicExportData(slug)
}

export function getQuest(epicSlug: string, questSlug: string): Promise<Quest | null> {
  return window.cfab.store.getQuest(epicSlug, questSlug)
}

export function getGrail(epicSlug: string, questSlug: string): Promise<GrailDocument> {
  return window.cfab.store.getGrail(epicSlug, questSlug)
}

export function getShard(
  epicSlug: string,
  questSlug: string,
  shardSlug: string
): Promise<ShardDocument | null> {
  return window.cfab.store.getShard(epicSlug, questSlug, shardSlug)
}

export function getRoadmaps(): Promise<RoadmapRead<RoadmapListEntry[]>> {
  return window.cfab.store.getRoadmaps()
}

export function getRoadmap(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapView>> {
  return window.cfab.store.getRoadmap(epicSlug, slug)
}

export function getRoadmapLog(epicSlug: string, slug: string): Promise<RoadmapRead<RoadmapLog>> {
  return window.cfab.store.getRoadmapLog(epicSlug, slug)
}

export function getFeatureRoadmapItems(epicSlug: string, featureSlug: string): Promise<RoadmapRead<FeatureRoadmapItems>> {
  return window.cfab.store.getFeatureRoadmapItems(epicSlug, featureSlug)
}

export function getFeature(epicSlug: string, featureSlug: string): Promise<Feature | null> {
  return window.cfab.store.getFeature(epicSlug, featureSlug)
}

export function getRD(epicSlug: string, featureSlug: string, rdSlug: string): Promise<DocumentContent> {
  return window.cfab.store.getRD(epicSlug, featureSlug, rdSlug)
}

export function getPlan(epicSlug: string, featureSlug: string, planSlug: string): Promise<DocumentContent> {
  return window.cfab.store.getPlan(epicSlug, featureSlug, planSlug)
}

export function listRunMirror(epicSlug: string, featureSlug: string, runId: string): Promise<RunMirrorEntry[]> {
  return window.cfab.store.listRunMirror(epicSlug, featureSlug, runId)
}

export function getReport(
  epicSlug: string,
  featureSlug: string,
  runId: string,
  reportType: ReportType
): Promise<DocumentContent> {
  return window.cfab.store.getReport(epicSlug, featureSlug, runId, reportType)
}

// No manual cache invalidation: the watcher sees the CLI's write and every planning subscriber reads again.

/** Not every `cfab` build has `unarchive-epic`, so callers check `cli.capabilities()` before passing `active`. */
export function updateEpicStatus(slug: string, status: 'active' | 'archived'): Promise<void> {
  const verb = status === 'archived' ? 'archive-epic' : 'unarchive-epic'
  return window.cfab.cli.mutate(verb, { slug }).then((result) => unwrap(result, verb))
}

/** The CLI refuses to delete an epic that still has quests or features. */
export function deleteEpic(slug: string): Promise<void> {
  return window.cfab.cli.mutate('delete-epic', { slug }).then((result) => unwrap(result, 'delete-epic'))
}

/**
 * Only `executed` can be set (by `mark-executed`); any other status is rejected, because the CLI has no general
 * status verb. Callers check `cli.capabilities()['mark-executed']` first.
 */
export function updateFeatureStatus(
  epicSlug: string,
  featureSlug: string,
  status: FeatureSummary['status']
): Promise<void> {
  if (status !== 'executed') {
    return Promise.reject(
      new Error('Set status — CLI verb not yet available (D:1 pending: general feature status set)')
    )
  }
  return window.cfab.cli
    .mutate('mark-executed', { epicSlug, featureSlug })
    .then((result) => unwrap(result, 'mark-executed'))
}
