// Watcher-topic domain types (RD d4-watcher-topics, R1/R2/R4/R6/R7/R8).
// Single-sourced between the main-process WatcherService and the renderer's
// `useTopic` hook (imported directly by both, plus the IPC layer) -- a type
// error on one side fails the build on both, matching the `@shared/*`
// convention D:2/D:3 already established. Contains no fs/electron imports so
// it bundles cleanly in every process (main, preload, renderer).

/**
 * The panel-catalog §6 topic vocabulary (RD R1/R6 Technical Context -> "The
 * Topic Model"). Every classified fs event, on-demand source-root event, and
 * the branch special case fires one of these shapes. Parametrized members
 * are template-literal types for documentation value only -- topics are
 * always compared/transmitted as plain strings at runtime (`topic:<name>`
 * IPC channel naming, R4).
 */
export type TopicName =
  | 'knowledge/*'
  | 'knowledge/integrations/*'
  | `knowledge/${string}/*`
  | `knowledge/${string}/code-map/*`
  | 'planning/*'
  | `planning/${string}`
  | `planning/${string}/quests/${string}/*`
  | `planning/${string}/features/${string}/*`
  | `planning/${string}/roadmaps/${string}/*`
  | 'factory/runs/*'
  | `factory/runs/${string}/*`
  | `file:${string}`
  | `source:${string}`
  | `git:${string}`
  | 'branch'

/**
 * The store entity a classified topic event resolved to (RD R1/R7) -- named
 * loosely enough to cover every domain (knowledge/planning/factory) without
 * inventing a fourth vocabulary. Consumed by `activityClassifier.ts` (R7) to
 * build both the `activity:entry` shape and the SessionRegistry
 * correlation-input shape. Never carries a raw fs path outside the
 * store/source roots (handoff §9) -- `id` is always a store-relative slug/
 * runId/projectId, never an absolute path.
 */
export type EntityKind =
  | 'project'
  | 'integration'
  | 'epic'
  | 'quest'
  | 'feature'
  | 'roadmap'
  | 'run'
  | 'source-root'

export interface EntityRef {
  kind: EntityKind
  /** The entity's own slug/id (e.g. a runId, projectId, questSlug). */
  id: string
  /** Ancestor ids, outermost first (e.g. `[epicSlug]` for a quest/feature). */
  parents?: readonly string[]
}

/**
 * The coalesced `topic:<name>` event payload (RD R2/R4) -- what
 * `WatcherService` pushes to a topic's subscribers after debounce + burst
 * coalescing. Never carries a raw fs path outside the store/source roots
 * (handoff §9); `entityRef` is the resolved-entity alternative.
 */
export interface TopicEvent {
  topic: TopicName
  /** Number of coalesced same-topic writes folded into this emission (1 for a single write). */
  count: number
  /**
   * Past the burst threshold (R2), instructs subscribers to re-read current
   * state rather than replay intermediates -- the same "on-disk file is the
   * truth" rule R9's dropped `seq`/`catch_up` and R7's resubscribe re-read
   * both rely on. `false` for a single/small coalesced write.
   */
  reread: boolean
  /** Optional mtime-or-generation de-dupe hint (never replay state, R2/R4). */
  generation?: number
  mtime?: number
  entityRef?: EntityRef
}

/** `watch.status()`'s return shape (RD R8) -- the StatusBar's watcher-health render. */
export type WatcherHealth = 'ok' | 'degraded' | 'manifest-absent'

export interface WatcherStatus {
  health: WatcherHealth
  /** Human-readable reason, present whenever `health !== 'ok'`. */
  message?: string
  /** `Date.now()` of the last health transition. */
  since: number
}

/**
 * The `activity:entry` shape (RD R7) -- a classified topic event enriched
 * into a human-readable feed line for D:14's activity panel. D:4 defines the
 * shape; D:14 owns the panel/follow-mode/filtering.
 */
export interface ActivityEntry {
  topic: TopicName
  entityRef?: EntityRef
  /** Human-readable line, e.g. "planner wrote grail — atlas-portal/checkout-v2". */
  classification: string
  count: number
  timestamp: number
}

/**
 * The SessionRegistry activity-correlation input shape (RD R7) -- D:4 defines
 * it; D:6 owns correlating it under a session's attached entity into that
 * session's last-activity line.
 */
export interface ActivityCorrelationInput {
  topic: TopicName
  entityRef?: EntityRef
  timestamp: number
}
