// Watcher topic types, shared by the main-process WatcherService and the renderer; no fs or electron imports.

/** On the wire a topic is a plain string (IPC channel `topic:<name>`). */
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
  | 'backlogs/*'
  | `backlogs/${string}/*`
  | 'factory/runs/*'
  | `factory/runs/${string}/*`
  | `file:${string}`
  | `source:${string}`
  | `git:${string}`
  | 'branch'

/** The store entity a topic event is about. */
export type EntityKind =
  | 'project'
  | 'integration'
  | 'epic'
  | 'quest'
  | 'feature'
  | 'roadmap'
  | 'run'
  | 'backlog'
  | 'source-root'

export interface EntityRef {
  kind: EntityKind
  /** A slug or id such as a runId, never an absolute path. */
  id: string
  /** Ancestor ids, outermost first (e.g. `[epicSlug]` for a quest/feature). */
  parents?: readonly string[]
}

/** What a topic's subscribers receive after debouncing and coalescing. */
export interface TopicEvent {
  topic: TopicName
  count: number
  /** Set past the burst threshold: re-read the current state rather than follow each change. */
  reread: boolean
  /** A de-dupe hint only. */
  generation?: number
  mtime?: number
  entityRef?: EntityRef
}

export type WatcherHealth = 'ok' | 'degraded' | 'manifest-absent'

export interface WatcherStatus {
  health: WatcherHealth
  /** Present whenever `health !== 'ok'`. */
  message?: string
  /** `Date.now()` of the last health transition. */
  since: number
}

/** A topic event turned into a line of the activity feed. */
export interface ActivityEntry {
  topic: TopicName
  entityRef?: EntityRef
  /** Human-readable line, e.g. "planner wrote grail — atlas-portal/checkout-v2". */
  classification: string
  count: number
  timestamp: number
}

/** Lets SessionRegistry put a topic event into the last-activity line of the session attached to its entity. */
export interface ActivityCorrelationInput {
  topic: TopicName
  entityRef?: EntityRef
  timestamp: number
}
