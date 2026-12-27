// Store-relative paths of planning documents, for watcher topic names and MarkdownViewer's link resolution;
// document contents are read over IPC. Joined with `/`, not `node:path`: these are topic names, and the
// renderer has no Node.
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
