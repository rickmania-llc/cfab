// Maps a store path to its topics. The queryKey binding table is in `src/shared/topicBindings.ts`, because the
// renderer hooks use it too.

import type { EntityRef, TopicName } from '../../shared/types/topics'


export {
  BINDING_TABLE,
  queryKeysForTopic,
  type BindingRow,
  type Invalidation,
  type PredicateInvalidation,
  type PrefixInvalidation,
  type QueryKey
} from '../../shared/topicBindings'

/** The CLI's search indexes, not content. Keep in step with `FORBIDDEN_BASENAMES` in `store/readScope.ts`. */
const NEVER_CLASSIFY_BASENAMES = new Set(['knowledge.db', 'embeddings.npz'])

export interface ClassifiedEvent {
  /** The most specific topic first, the root topic last. */
  topics: readonly TopicName[]
  entityRef?: EntityRef
}

/** Takes a path relative to the store, with forward slashes. Returns null for the manifest and unknown paths. */
export function classifyPath(relPath: string): ClassifiedEvent | null {
  const segments = relPath.split('/').filter((segment) => segment.length > 0)
  if (segments.length === 0) return null

  const basename = segments[segments.length - 1]
  if (NEVER_CLASSIFY_BASENAMES.has(basename)) return null
  if (segments.length === 1 && basename === 'manifest.json') return null

  const [root, ...rest] = segments

  if (root === 'knowledge') {
    return classifyKnowledge(rest)
  }
  if (root === 'planning') {
    return classifyPlanning(rest)
  }
  if (root === 'factory') {
    return classifyFactory(rest)
  }
  if (root === 'backlogs') {
    return classifyBacklogs(rest)
  }
  return null
}

function classifyKnowledge(rest: readonly string[]): ClassifiedEvent | null {
  const KNOWLEDGE_ROOT: TopicName = 'knowledge/*'

  if (rest[0] === 'integrations') {
    return { topics: ['knowledge/integrations/*', KNOWLEDGE_ROOT] }
  }
  if (rest[0] === 'projects' && rest[1]) {
    const projectId = rest[1]
    const entityRef: EntityRef = { kind: 'project', id: projectId }
    if (rest[2] === 'code-map') {
      return {
        topics: [`knowledge/${projectId}/code-map/*`, `knowledge/${projectId}/*`, KNOWLEDGE_ROOT],
        entityRef
      }
    }
    return { topics: [`knowledge/${projectId}/*`, KNOWLEDGE_ROOT], entityRef }
  }
  return { topics: [KNOWLEDGE_ROOT] }
}

function classifyPlanning(rest: readonly string[]): ClassifiedEvent | null {
  const PLANNING_ROOT: TopicName = 'planning/*'

  if (rest[0] === 'epics' && rest[1]) {
    const epicSlug = rest[1]
    const epicTopic: TopicName = `planning/${epicSlug}`

    if (rest[2] === 'quests' && rest[3]) {
      const questSlug = rest[3]
      return {
        topics: [`planning/${epicSlug}/quests/${questSlug}/*`, epicTopic, PLANNING_ROOT],
        entityRef: { kind: 'quest', id: questSlug, parents: [epicSlug] }
      }
    }
    if (rest[2] === 'features' && rest[3]) {
      const featureSlug = rest[3]
      return {
        topics: [`planning/${epicSlug}/features/${featureSlug}/*`, epicTopic, PLANNING_ROOT],
        entityRef: { kind: 'feature', id: featureSlug, parents: [epicSlug] }
      }
    }
    if (rest[2] === 'roadmaps' && rest.length >= 5) {
      const roadmapSlug = rest[3]
      return {
        topics: [`planning/${epicSlug}/roadmaps/${roadmapSlug}/*`, epicTopic, PLANNING_ROOT],
        entityRef: { kind: 'roadmap', id: roadmapSlug, parents: [epicSlug] }
      }
    }
    return { topics: [epicTopic, PLANNING_ROOT], entityRef: { kind: 'epic', id: epicSlug } }
  }
  return { topics: [PLANNING_ROOT] }
}

function classifyFactory(rest: readonly string[]): ClassifiedEvent | null {
  const FACTORY_ROOT: TopicName = 'factory/runs/*'

  if (rest[0] === 'runs' && rest[1]) {
    const runId = rest[1]
    return {
      topics: [`factory/runs/${runId}/*`, FACTORY_ROOT],
      entityRef: { kind: 'run', id: runId }
    }
  }
  return { topics: [FACTORY_ROOT] }
}

/** What a write of the CLI leaves beside a file for a moment. The rename onto the file itself is the change. */
const PASSING_FILE = /\.(lock|tmp|bak)$/

function classifyBacklogs(rest: readonly string[]): ClassifiedEvent | null {
  if (rest.length === 0 || PASSING_FILE.test(rest[rest.length - 1])) return null
  const BACKLOGS_ROOT: TopicName = 'backlogs/*'
  if (rest.length === 1) return { topics: [BACKLOGS_ROOT] }
  return { topics: [`backlogs/${rest[0]}/*`, BACKLOGS_ROOT], entityRef: { kind: 'backlog', id: rest[0] } }
}
