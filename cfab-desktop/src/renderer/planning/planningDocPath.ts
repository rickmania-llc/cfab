// Resolves planning identity coordinates into the cfab-dir-relative file
// path D:4's WatcherService would classify a write to as (RD d11-planning-
// panels R7) -- mirrors `knowledge/knowledgeDocPath.ts`'s own precedent
// (D:10 R6): needed to construct the `file:{path}` topic name a hook
// subscribes to for live-reload, AND as the `path` prop `MarkdownViewer`
// (D:8) needs for internal store-link resolution. Every actual READ still
// goes through `store.getRD`/`getPlan`/`getReport`/`getGrail`/`getShard` (or
// the embedded `Epic.description`/`Feature.frd_content` fields) over IPC,
// never this module.
//
// Verified string-for-string against `src/main/store/pathResolver.ts` (D:3,
// executed) -- the exact same segment/filename vocabulary
// (`storePaths.ts`), joined with `/` (never `node:path`'s `join`, which is
// platform-dependent and renderer code must stay Node-free per the D:2
// sandbox posture) since a topic name is a POSIX-style store-relative
// string, not a filesystem path this process ever opens directly.
import {
  EPICS_SEGMENT,
  EPIC_DESCRIPTION_FILENAME,
  FEATURES_SEGMENT,
  FEATURE_FRD_FILENAME,
  PLANNING_DIRNAME,
  PLANS_SEGMENT,
  QUESTS_SEGMENT,
  QUEST_GRAIL_FILENAME,
  RDS_SEGMENT,
  SHARDS_SEGMENT
} from '../../shared/storePaths'
import type { ReportType } from '../../shared/types/planning'
import { legacyReportFilename, mirrorArtifactPath } from '../../shared/runArtifacts'

function epicDir(epicSlug: string): string {
  return `${PLANNING_DIRNAME}/${EPICS_SEGMENT}/${epicSlug}`
}

function questDir(epicSlug: string, questSlug: string): string {
  return `${epicDir(epicSlug)}/${QUESTS_SEGMENT}/${questSlug}`
}

function featureDir(epicSlug: string, featureSlug: string): string {
  return `${epicDir(epicSlug)}/${FEATURES_SEGMENT}/${featureSlug}`
}

export function epicDescriptionFilePath(epicSlug: string): string {
  return `${epicDir(epicSlug)}/${EPIC_DESCRIPTION_FILENAME}`
}

export function questGrailFilePath(epicSlug: string, questSlug: string): string {
  return `${questDir(epicSlug, questSlug)}/${QUEST_GRAIL_FILENAME}`
}

export function questShardFilePath(epicSlug: string, questSlug: string, shardSlug: string): string {
  return `${questDir(epicSlug, questSlug)}/${SHARDS_SEGMENT}/${shardSlug}.md`
}

export function featureFrdFilePath(epicSlug: string, featureSlug: string): string {
  return `${featureDir(epicSlug, featureSlug)}/${FEATURE_FRD_FILENAME}`
}

export function rdFilePath(epicSlug: string, featureSlug: string, rdSlug: string): string {
  return `${featureDir(epicSlug, featureSlug)}/${RDS_SEGMENT}/${rdSlug}.md`
}

export function planFilePath(epicSlug: string, featureSlug: string, planSlug: string): string {
  return `${featureDir(epicSlug, featureSlug)}/${PLANS_SEGMENT}/${planSlug}.md`
}

export function reportFilePath(
  epicSlug: string,
  featureSlug: string,
  runId: string,
  reportType: ReportType
): string {
  return mirrorArtifactPath(epicSlug, featureSlug, runId, legacyReportFilename(reportType))
}
