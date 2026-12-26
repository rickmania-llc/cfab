// Classifies a cfab-dir-relative store path into a typed `EntityRef`, or `null` for anything it does not
// recognise: a pure function with no I/O, shared by EntityChip and MarkdownViewer's store links. It is the
// inverse of the main process's path builders. Index and listing JSON files are not single documents and
// stay unresolved; every file of a run, in its run dir or a feature's mirror, resolves to a run artifact.
import {
  CODE_MAP_INDEX_FILENAME,
  CODE_MAP_SEGMENT,
  EPIC_DESCRIPTION_FILENAME,
  EPIC_JSON_FILENAME,
  FACTORY_RUNS_SEGMENT,
  FEATURE_FRD_FILENAME,
  FEATURE_JSON_FILENAME,
  FEATURES_SEGMENT,
  INTEGRATIONS_SEGMENT,
  KNOWLEDGE_DIRNAME,
  PLANNING_DIRNAME,
  PLANS_SEGMENT,
  PROJECT_OVERVIEW_FILENAME,
  PROJECT_TECH_STACK_FILENAME,
  PROJECTS_SEGMENT,
  QUEST_GOAL_FILENAME,
  QUEST_GRAIL_FILENAME,
  QUEST_JSON_FILENAME,
  QUESTS_SEGMENT,
  RDS_SEGMENT,
  ROADMAP_DOCS_SEGMENT,
  ROADMAP_JSON_FILENAME,
  ROADMAPS_SEGMENT,
  SHARDS_SEGMENT,
  SYSTEMS_SEGMENT
} from './storePaths'
import type { EntityRef } from './entity'
import { isDocName } from './roadmap/roadmapIds'

/** Strips a leading slash and rejects any `..` traversal segment (mirrors the defensive discipline of D:3's `projectDocRelativePath`) -- returns `null` for a path this resolver must never classify. */
function normalize(path: string): string[] | null {
  const stripped = path.replace(/^\/+/, '').trim()
  if (!stripped) return null
  const segments = stripped.split('/')
  if (segments.some((segment) => segment === '..' || segment === '.')) return null
  return segments
}

function stripMd(filename: string): string {
  return filename.endsWith('.md') ? filename.slice(0, -3) : filename
}

function resolvePlanning(segments: readonly string[]): EntityRef | null {
  // segments[0] === PLANNING_DIRNAME, segments[1] === 'epics'
  if (segments[1] !== 'epics' || segments.length < 3) return null
  const epic = segments[2]

  if (segments.length === 3) {
    // "or the epic root" (R4 table).
    return { entityType: 'epic', ref: { epic } }
  }

  const rest3 = segments[3]

  if (segments.length === 4) {
    if (rest3 === EPIC_JSON_FILENAME || rest3 === EPIC_DESCRIPTION_FILENAME) {
      return { entityType: 'epic', ref: { epic } }
    }
    return null
  }

  if (rest3 === QUESTS_SEGMENT && segments.length >= 5) {
    const quest = segments[4]
    if (segments.length === 6) {
      const filename = segments[5]
      if (filename === QUEST_JSON_FILENAME || filename === QUEST_GOAL_FILENAME) {
        return { entityType: 'quest', ref: { epic, quest } }
      }
      if (filename === QUEST_GRAIL_FILENAME) {
        return { entityType: 'grail', ref: { epic, quest } }
      }
      return null
    }
    if (segments.length === 7 && segments[5] === SHARDS_SEGMENT) {
      const shardFile = segments[6]
      if (!shardFile.endsWith('.md')) return null
      return { entityType: 'shard', ref: { epic, quest, shard: stripMd(shardFile) } }
    }
    return null
  }

  if (rest3 === ROADMAPS_SEGMENT && segments.length >= 6) {
    const roadmap = segments[4]
    if (segments.length === 6 && segments[5] === ROADMAP_JSON_FILENAME) {
      return { entityType: 'roadmap', ref: { epic, roadmap } }
    }
    if (segments.length === 7 && segments[5] === ROADMAP_DOCS_SEGMENT && segments[6].endsWith('.md')) {
      const doc = stripMd(segments[6])
      return isDocName(doc) ? { entityType: 'roadmap', ref: { epic, roadmap, doc } } : null
    }
    return null
  }

  if (rest3 === FEATURES_SEGMENT && segments.length >= 5) {
    const feature = segments[4]
    if (segments.length === 6) {
      const filename = segments[5]
      if (filename === FEATURE_FRD_FILENAME || filename === FEATURE_JSON_FILENAME) {
        return { entityType: 'feature', ref: { epic, feature } }
      }
      return null
    }
    if (segments.length === 7 && segments[5] === RDS_SEGMENT) {
      const rdFile = segments[6]
      if (!rdFile.endsWith('.md')) return null
      return { entityType: 'rd', ref: { epic, feature, rd: stripMd(rdFile) } }
    }
    if (segments.length === 7 && segments[5] === PLANS_SEGMENT) {
      const planFile = segments[6]
      if (!planFile.endsWith('.md')) return null
      return { entityType: 'plan', ref: { epic, feature, plan: stripMd(planFile) } }
    }
    if (segments.length >= 8 && segments[5] === FACTORY_RUNS_SEGMENT) {
      const name = runArtifactName(segments.slice(7))
      if (!name) return null
      return { entityType: 'run-artifact', ref: { run: segments[6], name, mirror: { epic, feature } } }
    }
    return null
  }

  return null
}

/**
 * `knowledge/projects/{project}/code-map/{...}/index.md` (or a directly-
 * named `{...}.md` node doc) -> the code-map-node's own `path` (the segment
 * chain between `code-map/` and the terminal filename; `''` for the
 * project's own code-map root, e.g. `code-map/index.md`).
 */
function resolveCodeMapNode(project: string, subSegments: readonly string[]): EntityRef | null {
  if (subSegments.length === 0) return null
  const last = subSegments[subSegments.length - 1]
  if (last === CODE_MAP_INDEX_FILENAME) {
    return { entityType: 'code-map-node', ref: { project, path: subSegments.slice(0, -1).join('/') } }
  }
  if (last.endsWith('.md')) {
    const withoutExt = [...subSegments.slice(0, -1), stripMd(last)]
    return { entityType: 'code-map-node', ref: { project, path: withoutExt.join('/') } }
  }
  return null
}

function resolveKnowledge(segments: readonly string[]): EntityRef | null {
  // segments[0] === KNOWLEDGE_DIRNAME
  if (segments[1] === INTEGRATIONS_SEGMENT && segments.length === 3) {
    const filename = segments[2]
    if (filename === 'index.json' || !filename.endsWith('.md')) return null
    return { entityType: 'integration', ref: { slug: stripMd(filename) } }
  }

  if (segments[1] === PROJECTS_SEGMENT && segments.length >= 3) {
    const project = segments[2]

    if (segments.length === 4) {
      const filename = segments[3]
      if (filename === PROJECT_OVERVIEW_FILENAME || filename === PROJECT_TECH_STACK_FILENAME) {
        return { entityType: 'project', ref: { project } }
      }
      return null
    }

    if (segments[3] === SYSTEMS_SEGMENT && segments.length === 5) {
      const filename = segments[4]
      if (!filename.endsWith('.md')) return null
      return { entityType: 'system', ref: { project, slug: stripMd(filename) } }
    }

    if (segments[3] === CODE_MAP_SEGMENT && segments.length >= 5) {
      return resolveCodeMapNode(project, segments.slice(4))
    }

    return null
  }

  return null
}

/** A top-level run file, or a file at `evidence/{case}/{file}`; nothing else inside a run folder resolves. */
function runArtifactName(rest: readonly string[]): string | null {
  if (rest.length === 1 && rest[0]) return rest[0]
  if (rest.length === 3 && rest[0] === 'evidence' && rest[1] && rest[2]) return rest.join('/')
  if (rest.length === 2 && rest[0] === 'evidence' && rest[1] === 'index.json') return rest.join('/')
  return null
}

function resolveFactory(segments: readonly string[]): EntityRef | null {
  // segments[0] === 'factory'
  if (segments[1] !== 'runs' || segments.length < 4 || !segments[2]) return null
  const name = runArtifactName(segments.slice(3))
  return name ? { entityType: 'run-artifact', ref: { run: segments[2], name } } : null
}

/**
 * Maps a cfab-dir-relative artifact path to a typed `EntityRef`, or `null`
 * for anything unrecognized -- never throws, never touches the filesystem.
 */
export function resolveEntityRef(path: string): EntityRef | null {
  const segments = normalize(path)
  if (!segments || segments.length === 0) return null

  if (segments[0] === PLANNING_DIRNAME) return resolvePlanning(segments)
  if (segments[0] === KNOWLEDGE_DIRNAME) return resolveKnowledge(segments)
  if (segments[0] === 'factory') return resolveFactory(segments)

  return null
}
