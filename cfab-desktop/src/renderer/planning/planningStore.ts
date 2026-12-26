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

// ---------------------------------------------------------------------
// Mutations -- re-back onto `cli.mutate` (severance item 8: the manual
// `useQueryClient` invalidation the port's mutations drove drops out
// entirely; `topic:planning/*` re-reads every subscriber once the watcher
// observes the CLI's write, R7).
// ---------------------------------------------------------------------

/**
 * `updateEpicStatus(slug, status)` -> `cli.mutate('archive-epic'|'unarchive-epic', {slug})`
 * (CLI Verb Audit: `archive-epic` ships today; `unarchive-epic` is a D:1
 * item -- gate the `active` direction behind `cli.capabilities()` at the
 * call site, this function does not probe itself).
 */
export function updateEpicStatus(slug: string, status: 'active' | 'archived'): Promise<void> {
  const verb = status === 'archived' ? 'archive-epic' : 'unarchive-epic'
  return window.cfab.cli.mutate(verb, { slug }).then((result) => unwrap(result, verb))
}

/** `deleteEpic(slug)` -> `cli.mutate('delete-epic', {slug})` (server-side guard: refuses while >=1 quest/feature, exit 1 -- surfaces as `result.ok:false`). */
export function deleteEpic(slug: string): Promise<void> {
  return window.cfab.cli.mutate('delete-epic', { slug }).then((result) => unwrap(result, 'delete-epic'))
}

/**
 * `updateFeatureStatus(e, f, status)` -> `cli.mutate('mark-executed', {epicSlug, featureSlug})`
 * for the one transition the installed binary supports today
 * (`complete` -> `executed`). The frozen signature keeps the full
 * `FeatureSummary['status']` union (never narrowed) so a caller passing a
 * status this binary doesn't support yet gets an honest rejection rather
 * than a hook whose signature silently changed -- CLI Verb Audit: a general
 * `feature status set` is a blocking D:1 gap, not a D:11 workaround; the
 * call site gates on `cli.capabilities()['mark-executed']` before calling
 * this at all.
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
