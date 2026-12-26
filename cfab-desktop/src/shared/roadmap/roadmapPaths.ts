import { EPICS_SEGMENT, PLANNING_DIRNAME, ROADMAP_DOCS_SEGMENT, ROADMAPS_SEGMENT } from '../storePaths'
import { isDocName, isEpicArg, isRoadmapSlug } from './roadmapIds'

/** The store-relative path of a roadmap document, or null when any part fails its name rule. */
export function roadmapDocPath(epic: string, slug: string, name: string): string | null {
  if (!isEpicArg(epic) || !isRoadmapSlug(slug) || !isDocName(name)) return null
  return [PLANNING_DIRNAME, EPICS_SEGMENT, epic, ROADMAPS_SEGMENT, slug, ROADMAP_DOCS_SEGMENT, `${name}.md`].join('/')
}
