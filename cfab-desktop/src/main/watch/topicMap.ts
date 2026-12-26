// The queryKey<->topic binding table + path->topic classification (RD
// d4-watcher-topics R1/R6) -- THE keystone artifact this feature exists to
// produce (plan pin 12). Authored verbatim from the RD's normative binding
// table (RD "Requirements" #6) so `useTopic` (R5) and every panel FRD
// (D:10-D:15) read one single-sourced artifact and never drift or
// re-derive the mapping/ancestor-bubbling rule themselves.
//
// Deliberately import-free of `node:*`/`electron` -- every function here is
// a pure string transform, never an fs read (RD R1 "Pattern: deterministic
// functions over paths").
//
// The module's two halves now live across two files: the binding table (R6)
// sits in `src/shared/topicBindings.ts` (re-exported below) because the
// renderer hooks consume it directly and each composite tsconfig project
// must list every file in its program (TS6307); the path-classification
// half (R1) stays here, colocated with the watcher code that consumes it --
// it is main-process-only surface.

import type { EntityRef, TopicName } from '../../shared/types/topics'


// The binding table (R6) now lives in `src/shared/topicBindings.ts` so the
// renderer hooks can import it without reaching into `src/main/` (TS6307
// under `tsc -b` composite projects; e2e M-15). Re-exported here so
// main-process consumers keep one import surface for the keystone artifact.
export {
  BINDING_TABLE,
  queryKeysForTopic,
  type BindingRow,
  type Invalidation,
  type PredicateInvalidation,
  type PrefixInvalidation,
  type QueryKey
} from '../../shared/topicBindings'

// ---------------------------------------------------------------------
// Path -> topic classification (RD R1) -- landed once WatcherService exists
// to consume it (plan step 2). Every fs write under the cfab-dir subtree
// classifies to the most-specific topic AND its ancestors (this is the
// producing half of the ancestor-bubbling rule `queryKeysForTopic` consumes
// above), so a subscriber at any level is notified.
// ---------------------------------------------------------------------

/**
 * Basenames the classifier must never treat as a content topic (RD R1) --
 * CLI-internal derived indices, mirroring `readScope.ts`'s
 * `FORBIDDEN_BASENAMES` (search/FTS/vector is a CLI concern, locked D5; the
 * watcher owns no index logic either). Kept as its own small set here
 * (rather than importing `readScope.ts`) because that module lives under
 * `src/main/store/` and isn't part of this feature's file surface -- the two
 * lists are intentionally identical and must be kept in sync by hand.
 */
const NEVER_CLASSIFY_BASENAMES = new Set(['knowledge.db', 'embeddings.npz'])

export interface ClassifiedEvent {
  /** Most-specific topic first, then ancestors, root-most last. */
  topics: readonly TopicName[]
  entityRef?: EntityRef
}

/**
 * Classifies one cfab-dir-relative path (forward-slash separated,
 * `manifest.json`/CLI-internal-index-free) into its topic + ancestor set.
 * Pure and deterministic -- no fs access, so it's exercised directly against
 * fixture paths in manual verification (RD R1 Notes). Returns `null` for a
 * path this feature does not classify: `manifest.json` (branchWatcher.ts
 * owns that exclusively, R3), a never-classify basename, or anything outside
 * the three known content roots (an unclassifiable path -- R8 degrades this
 * to a no-op, never a crash).
 */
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
  // `knowledge/projects.json` or anything else directly under the knowledge
  // root: coarse root topic only.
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
    // epic.json / description.md directly under the epic dir.
    return { topics: [epicTopic, PLANNING_ROOT], entityRef: { kind: 'epic', id: epicSlug } }
  }
  // `planning/epics.json`: coarse root topic only.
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
